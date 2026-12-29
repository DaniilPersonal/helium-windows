"""Deterministic local workload pages and the loopback server that serves them."""
import collections
import hashlib
import http.server
import threading
import time
from urllib.parse import parse_qs, urlsplit

# Reports "ready" after the first frame following load has been produced.
_BEACON = """
addEventListener('load', () => requestAnimationFrame(() => setTimeout(() =>
  fetch('/ready' + location.search, {cache: 'no-store'}))));
"""

STARTUP_PAGE = f"""<!doctype html><meta charset=utf-8><title>startup</title>
<h1>Benchmark start page</h1><script>{_BEACON}</script>"""

# Used for tab memory: fixed DOM, retained JS heap and canvas pixels.
# Completion is a flag polled over DevTools, so it does not depend on the
# browser producing a frame.
TAB_PAGE = f"""<!doctype html><meta charset=utf-8><title>tab</title>
<style>p{{font:14px sans-serif;margin:2px}}</style>
<canvas id=c width=800 height=600></canvas><div id=d></div><script>
const d = document.getElementById('d');
for (let i = 0; i < 1500; i++) {{
  const p = document.createElement('p');
  p.textContent = 'Row ' + i + ' the quick brown fox jumps over the lazy dog';
  d.appendChild(p);
}}
window.retained = Array.from({{length: 50000}}, (_, i) => ({{id: i, label: 'item-' + i}}));
const g = document.getElementById('c').getContext('2d');
for (let i = 0; i < 400; i++) {{
  g.fillStyle = 'hsl(' + (i * 37 % 360) + ',60%,50%)';
  g.fillRect(i * 53 % 760, i * 97 % 560, 40, 40);
}}
d.offsetHeight;  // force layout now rather than at the next frame
addEventListener('load', () => window.benchmarkDone = true);
</script>"""

# Used for page load and responsiveness.
LOAD_PAGE = f"""<!doctype html><meta charset=utf-8><title>load</title>
<link rel=stylesheet href=/style.css><button id=b>update</button><div id=d></div>
<script src=/app.js></script><script>{_BEACON}</script>"""

STYLE = "".join(
    f".c{i}{{color:hsl({i % 360},50%,40%);padding:{i % 5}px}}\n" for i in range(2000))

APP = """
const root = document.getElementById('d');
function render(count, salt) {
  const fragment = document.createDocumentFragment();
  for (let i = 0; i < count; i++) {
    const e = document.createElement('div');
    e.className = 'c' + ((i + salt) % 2000);
    e.textContent = 'entry ' + ((i * 7919 + salt) % 100003);
    fragment.appendChild(e);
  }
  root.replaceChildren(fragment);
  return root.offsetHeight;  // force layout
}
render(3000, 0);
window.inputTimes = [];
let clicks = 0;
document.getElementById('b').addEventListener('click', event => {
  render(1000, ++clicks);
  requestAnimationFrame(() => setTimeout(() =>
    inputTimes.push(performance.now() - event.timeStamp)));
});
window.scriptWorkload = () => {
  const start = performance.now();
  let sum = 0;
  for (let round = 0; round < 20; round++) {
    const values = Array.from({length: 20000}, (_, i) => (i * 7919 + round) % 10007);
    values.sort((a, b) => a - b);
    sum += JSON.parse(JSON.stringify(values)).reduce((a, b) => a + b, 0);
    sum += render(500, round);
  }
  return {ms: performance.now() - start, sum};
};
"""

ROUTES = {
    "/start": ("text/html", STARTUP_PAGE),
    "/tab": ("text/html", TAB_PAGE),
    "/load": ("text/html", LOAD_PAGE),
    "/style.css": ("text/css", STYLE),
    "/app.js": ("text/javascript", APP),
}

# Used by the memory scenario: a full-window WebGL canvas, a long page to
# prepaint, a retained JavaScript heap and some garbage.
MIXED_PAGE = """<!doctype html><meta charset=utf-8><title>mixed</title>
<style>canvas{position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:-1}
div{height:60px;margin:4px;font:16px sans-serif}</style>
<canvas id=c></canvas><script>
const c = document.getElementById('c');
c.width = innerWidth * devicePixelRatio;
c.height = innerHeight * devicePixelRatio;
const gl = c.getContext('webgl');
if (gl) { gl.clearColor(0.9, 0.9, 1, 1); gl.clear(gl.COLOR_BUFFER_BIT); }
window.webgl = !!gl;
for (let i = 0; i < 400; i++) {
  const d = document.createElement('div');
  d.style.background = 'hsla(' + (i * 37 % 360) + ',60%,70%,0.5)';
  d.textContent = 'Block ' + i + ' the quick brown fox jumps over the lazy dog';
  document.body.appendChild(d);
}
const make = i => ({id: i, label: 'item-' + i});
window.retained = Array.from({length: 100000}, (_, i) => make(i));
for (let i = 0; i < 20; i++) Array.from({length: 100000}, (_, j) => make(j));
addEventListener('load', () => window.benchmarkDone = true);
</script>"""

# Returns the 95th percentile frame interval while scrolling down the page.
SCROLL_SCRIPT = """new Promise(done => {
  const times = [];
  const step = now => {
    times.push(now);
    if (times.length > 60) {
      const gaps = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b);
      done(gaps[Math.ceil(gaps.length * 0.95) - 1]);
      return;
    }
    scrollBy(0, 400);
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
})"""

EXTRA_ROUTES = {"/mixed": ("text/html", MIXED_PAGE)}


def workload_hash(routes=ROUTES):
    data = "".join(f"{path}\n{body}" for path, (_, body) in sorted(routes.items()))
    return hashlib.sha256(data.encode()).hexdigest()


class Server:
    """Serves ROUTES on loopback addresses and records when pages report ready.

    Every address in 127.0.0.0/8 is a separate site to the browser, so tabs get
    separate renderers without any host name resolution.
    """

    def __init__(self):
        self.ready = {}
        self.condition = threading.Condition()
        self.log = collections.deque(maxlen=200)  # for failure diagnostics
        self.servers = {}
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlsplit(self.path)
                if url.path == "/ready":
                    token = parse_qs(url.query).get("id", [""])[0]
                    with server.condition:
                        server.ready.setdefault(token, time.perf_counter())
                        server.condition.notify_all()
                    kind, body = "text/plain", ""
                elif url.path in ROUTES or url.path in EXTRA_ROUTES:
                    kind, body = {**ROUTES, **EXTRA_ROUTES}[url.path]
                else:
                    self.send_error(404)
                    return
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", kind + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, template, *args):
                # Also receives malformed requests, such as a TLS handshake.
                server.log.append(
                    f"{self.server.server_address[0]} {template % args}")

        self.handler = Handler
        self.port = 0
        self.listen("127.0.0.1")

    def listen(self, host):
        """Serve on another loopback address, using the same port."""
        if host not in self.servers:
            httpd = http.server.ThreadingHTTPServer((host, self.port), self.handler)
            self.port = httpd.server_address[1]
            self.servers[host] = httpd
            threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def url(self, path, token, host="127.0.0.1"):
        self.listen(host)
        return f"http://{host}:{self.port}{path}?id={token}"

    def wait_ready(self, tokens, timeout=60):
        """Return the time at which the last of the given pages became ready."""
        with self.condition:
            if not self.condition.wait_for(
                    lambda: all(t in self.ready for t in tokens), timeout):
                missing = [t for t in tokens if t not in self.ready]
                raise TimeoutError(f"pages did not finish loading: {missing}")
            return max(self.ready[t] for t in tokens)

    def close(self):
        for httpd in self.servers.values():
            httpd.shutdown()
            httpd.server_close()
