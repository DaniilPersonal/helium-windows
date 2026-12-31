#!/usr/bin/env python3
"""Compare Helium builds on Windows. See README.md in this directory."""
import argparse
import contextlib
import csv
import datetime
import hashlib
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import pages
from cdp import CDP, CDPError

SCENARIOS = ("startup", "idle", "tabs", "load")
# Opt-in: browsing-session memory (see flags.py) and first open of internal pages.
ALL_SCENARIOS = (*SCENARIOS, "memory", "webui", "newsite", "canvas")
WEBUI_PAGES = ("settings", "history", "downloads", "extensions",
               "bookmarks-side-panel.top-chrome")
# Bump when a metric changes meaning, so compare does not mix old and new runs.
SCHEMA = 2
# Paint entries appear only after the frame is on screen, which can be later
# than the page's ready report. startTime is the paint time, not the read time.
TIMINGS_SCRIPT = """new Promise(done => {
  const finish = fcp => {
    const nav = performance.getEntriesByType('navigation')[0];
    done({dcl: nav.domContentLoadedEventEnd, load: nav.loadEventEnd, fcp,
          visibility: document.visibilityState});
  };
  new PerformanceObserver(list => {
    const entry = list.getEntriesByName('first-contentful-paint')[0];
    if (entry) finish(entry.startTime);
  }).observe({type: 'paint', buffered: true});
  setTimeout(() => finish(null), 15000);
})"""
# Canvas noise must give a pixel the same value however much is read around it.
# Compares many sub-rectangle reads with one full read, which takes another path.
CANVAS_SCRIPT = """(() => {
  const w = 64, h = 48;
  let seed = 1, reads = 0, mismatches = 0, noised = 0, formats = 0;
  const random = n => (seed = seed * 48271 % 2147483647) % n;
  const rects = [[0, 0, w, h], [1, 1, 1, 1], [5, 7, 20, 11], [0, 0, 10, 10],
                 [w - 3, h - 3, 3, 3], [-2, -2, 8, 8], [10, 0, 5, h]];
  while (rects.length < 200)
    rects.push([random(w) - 2, random(h) - 2, 1 + random(20), 1 + random(20)]);
  for (const willReadFrequently of [false, true]) {
    for (const pixelFormat of ['rgba-unorm8', 'rgba-float16']) {
      const canvas = Object.assign(document.createElement('canvas'),
                                   {width: w, height: h});
      const context = canvas.getContext('2d', {willReadFrequently});
      const written = context.createImageData(w, h);
      written.data.forEach((_, i) =>
        written.data[i] = i % 4 == 3 ? 255 : 40 + random(176));
      context.putImageData(written, 0, 0);
      const full = context.getImageData(0, 0, w, h, {pixelFormat}).data;
      if (pixelFormat == 'rgba-unorm8')
        noised += full.filter((v, i) => v != written.data[i]).length;
      else if (full.BYTES_PER_ELEMENT == 1)
        continue;  // the format is not supported
      formats++;
      for (const [x, y, rw, rh] of rects) {
        const part = context.getImageData(x, y, rw, rh, {pixelFormat}).data;
        reads++;
        mismatches += part.some((v, i) => {
          const px = x + (i >> 2) % rw, py = y + Math.floor((i >> 2) / rw);
          const inside = px >= 0 && py >= 0 && px < w && py < h;
          return v !== (inside ? full[(py * w + px) * 4 + i % 4] : 0);
        });
      }
    }
  }
  // Time reads inside the canvas, which take the path that reads neighbours.
  const big = Object.assign(document.createElement('canvas'),
                            {width: 1024, height: 1024});
  const context = big.getContext('2d');
  context.fillStyle = '#357';
  context.fillRect(0, 0, 1024, 1024);
  const time = (count, size) => {
    context.getImageData(1, 1, size, size);
    const start = performance.now();
    for (let i = 0; i < count; i++) context.getImageData(1, 1, size, size);
    return (performance.now() - start) / count;
  };
  return {reads, mismatches, noised, formats,
          read_1px_us: 1000 * time(20000, 1), read_512px_us: 1000 * time(100, 512)};
})()"""
# Identical for every browser under test.
BROWSER_ARGS = [
    "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0",
    "--window-size=1280,800", "--window-position=0,0", "--no-proxy-server",
]
FORBIDDEN_ARGS = ("--user-data-dir", "--profile-directory", "--remote-debugging",
                  "--disk-cache-dir")


class Browser:
    """One launch of a browser with a caller-owned temporary profile."""

    def __init__(self, backend, exe, profile, url, extra_args):
        port_file = Path(profile, "DevToolsActivePort")
        port_file.unlink(missing_ok=True)
        self.cdp = None
        self.tree = backend.ProcessTree(
            [str(exe), f"--user-data-dir={profile}", *BROWSER_ARGS, *extra_args, url])
        try:
            self.started = time.perf_counter()
            self.tree.resume()
            self.port_file = port_file
        except BaseException:
            self.tree.close()
            raise

    def connect(self, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                port, path = self.port_file.read_text().split()
                self.cdp = CDP(int(port), path)
                return self.cdp
            except (OSError, ValueError):
                time.sleep(0.1)
        raise TimeoutError("browser did not open its DevTools port")

    def session(self, url_fragment):
        """Attach to the tab whose URL contains url_fragment."""
        for target in self.cdp.call("Target.getTargets")["targetInfos"]:
            if target["type"] == "page" and url_fragment in target["url"]:
                return self.cdp.call("Target.attachToTarget", {
                    "targetId": target["targetId"], "flatten": True})["sessionId"]
        raise CDPError(f"no tab matches {url_fragment}")

    def quit(self):
        """Close cleanly so a reused profile does not offer session restore."""
        if not self.cdp:
            self.connect()
        try:
            self.cdp.call("Browser.close", timeout=10)
        except (CDPError, OSError):
            pass  # the connection can drop before the reply arrives
        self.tree.wait(30)

    def close(self):
        if self.cdp:
            self.cdp.close()
        self.tree.close()


def remove_profile(path):
    for _ in range(20):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.5)  # Windows releases file locks asynchronously
    print(f"warning: could not delete temporary profile {path}", file=sys.stderr)


class Run:
    def __init__(self, options, backend, server):
        self.options, self.backend, self.server = options, backend, server
        self.token = 0
        self.details = {}
        self.label_args = []  # extra switches for the build being measured

    def new_url(self, path, host="127.0.0.1"):
        self.token += 1
        token = f"t{self.token}"
        return token, self.server.url(path, token, host)

    def launch(self, exe, profile, url):
        return Browser(self.backend, exe, profile, url,
                       [*self.options.browser_arg, *self.label_args])

    def diagnose(self, browser, url):
        """Describe the browser and server state after a failed navigation."""
        lines = [f"expected URL: {url}",
                 f"browser process exit code: {browser.tree.process.poll()}"]
        try:
            cdp = browser.cdp or browser.connect(5)
            targets = [t for t in cdp.call("Target.getTargets", timeout=5)["targetInfos"]
                       if t["type"] == "page"]
            lines += [f"tab: {t['url']} title={t['title']!r}" for t in targets]
            for target in [t for t in targets if t["url"] == url] or targets[-1:]:
                session = cdp.call("Target.attachToTarget", {
                    "targetId": target["targetId"], "flatten": True})["sessionId"]
                # A failed load shows Chromium's error page, with the net:: code.
                lines.append("page state: " + json.dumps(cdp.evaluate(
                    "({href: location.href, readyState: document.readyState,"
                    " visibility: document.visibilityState,"
                    " done: window.benchmarkDone === true,"
                    " paint: performance.getEntriesByType('paint').map(e => e.name),"
                    " text: String(document.body && document.body.innerText).slice(0, 300)})",
                    session, 5)))
        except Exception as error:  # diagnostics must not hide the failure
            lines.append(f"DevTools unavailable: {error!r}")
        lines.append("recent server requests:")
        lines += [f"  {entry}" for entry in list(self.server.log)[-10:]] or ["  none"]
        return "\n".join(lines)

    def await_page(self, browser, token, url):
        try:
            return self.server.wait_ready([token])
        except TimeoutError as error:
            raise TimeoutError(f"{error}\n{self.diagnose(browser, url)}") from None

    def navigate(self, browser, session, url):
        # Start-up work inside the browser can abort an early navigation.
        for _ in range(5):
            error = browser.cdp.call(
                "Page.navigate", {"url": url}, session).get("errorText")
            if not error:
                return
            if error != "net::ERR_ABORTED":
                break
            time.sleep(1)
        raise CDPError(f"navigation failed: {error}\n{self.diagnose(browser, url)}")

    def timed_start(self, exe, profile):
        token, url = self.new_url("/start")
        browser = self.launch(exe, profile, url)
        try:
            ready = self.await_page(browser, token, url)
            elapsed = (ready - browser.started) * 1000
            # Let first-run initialisation be written before closing.
            time.sleep(self.options.startup_settle)
            browser.quit()
        finally:
            browser.close()
        return elapsed

    def startup(self, exe, profile):
        # Fresh first: after a reboot, this is the only launch with a cold OS cache.
        yield "startup_fresh_profile", self.timed_start(exe, profile), "ms"
        self.timed_start(exe, profile)  # prime, discarded
        yield "startup_warm", self.timed_start(exe, profile), "ms"

    def sample_memory(self, browser, prefix):
        """Median of five samples: tree totals and a split by process type."""
        yield (f"{prefix}_sample_age",
               time.perf_counter() - browser.started, "s")
        samples = []
        for _ in range(5):
            processes = browser.cdp.call("SystemInfo.getProcessInfo")["processInfo"]
            types = {p["id"]: re.sub(r"\W+", "_", p["type"].lower()) for p in processes}
            samples.append(total_memory(browser.tree.memory(), types))
            time.sleep(1)
        for key in dict.fromkeys(k for s in samples for k in s):
            # An absent process type counts as zero; an unsupported total is left out.
            if key.endswith("private_working_set") and not all(
                    "private_working_set" in s for s in samples):
                continue
            value = statistics.median(s.get(key, 0) for s in samples)
            if key.endswith(("process_count", "untracked_processes")):
                yield f"{prefix}_{key}", value, "processes"
            else:
                yield f"{prefix}_{key}", value / 2**20, "MiB"

    def idle(self, exe, profile):
        token, url = self.new_url("/start")
        browser = self.launch(exe, profile, url)
        try:
            self.await_page(browser, token, url)
            browser.connect()
            time.sleep(self.options.settle)
            # Same point as tabs_N: settle seconds after the last page is ready.
            yield from self.sample_memory(browser, "idle")
            cpu, wall = browser.tree.cpu_seconds(), time.perf_counter()
            time.sleep(self.options.idle_seconds)
            used = browser.tree.cpu_seconds() - cpu
            elapsed = time.perf_counter() - wall
            # Percent of the whole machine, as Task Manager reports it.
            yield "idle_cpu", 100 * used / elapsed / os.cpu_count(), "percent"
            # Shows how much memory changes while the browser stays idle.
            yield from self.sample_memory(browser, "idle_late")
            browser.quit()
        finally:
            browser.close()

    def poll(self, browser, session, condition, timeout):
        """Evaluate condition in the page until true. Return False on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                if browser.cdp.evaluate(condition, session):
                    return True
            except CDPError:
                # Navigation can replace the script context mid-evaluation.
                if browser.tree.process.poll() is not None:
                    raise
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def wait_complete(self, browser, session, url, flag):
        self.wait_for(browser, session, url,
                      f"location.href === {json.dumps(url)} && ({flag})")

    def wait_for(self, browser, session, url, condition):
        if not self.poll(browser, session, condition, 60):
            raise TimeoutError(
                f"page did not report completion\n{self.diagnose(browser, url)}")

    def open_tabs(self, browser, start_token, start_url, count, path="/tab"):
        """Load count tabs one at a time. Return how many have painted.

        Readiness comes from polling the page, not from the frame-dependent
        HTTP beacon. A tab that has not painted is counted, not waited for.
        """
        cdp = browser.connect()
        # The first tab can appear in the target list shortly after start-up.
        deadline = time.monotonic() + 60
        while True:
            try:
                session = browser.session(f"id={start_token}")
                break
            except CDPError:
                if time.monotonic() >= deadline:
                    raise CDPError("start tab did not appear\n"
                                   + self.diagnose(browser, start_url)) from None
                time.sleep(0.1)
        self.wait_complete(browser, session, start_url,
                           "document.readyState === 'complete'")
        painted = 0
        for index in range(count):
            # One loopback address per tab: separate sites, separate renderers.
            _, url = self.new_url(path, f"127.0.0.{index + 2}")
            if index:
                target = cdp.call("Target.createTarget", {"url": "about:blank"})
                session = cdp.call("Target.attachToTarget", {
                    "targetId": target["targetId"], "flatten": True})["sessionId"]
            self.navigate(browser, session, url)
            self.wait_complete(browser, session, url, "window.benchmarkDone === true")
            # Normally immediate. Gives each tab a chance to paint while in front.
            painted += self.poll(
                browser, session,
                "performance.getEntriesByName('first-contentful-paint').length > 0", 5)
            cdp.call("Target.detachFromTarget", {"sessionId": session})
        return painted

    def tabs(self, exe, profile):
        for count in self.options.tabs:
            token, url = self.new_url("/start")
            browser = self.launch(exe, Path(profile, str(count)), url)
            try:
                painted = self.open_tabs(browser, token, url, count)
                if painted < count:
                    print(f"warning: only {painted} of {count} tabs painted; "
                          "memory may be understated", file=sys.stderr)
                yield f"tabs_{count}_painted_tabs", painted, "tabs"
                time.sleep(self.options.settle)
                processes = browser.cdp.call("SystemInfo.getProcessInfo")["processInfo"]
                renderers = sum(p["type"] == "renderer" for p in processes)
                if renderers < count:
                    raise CDPError(f"only {renderers} renderers for {count} tabs")
                yield f"tabs_{count}_renderer_count", renderers, "processes"
                yield from self.sample_memory(browser, f"tabs_{count}")
                browser.quit()
            finally:
                browser.close()

    def memory(self, exe, profile, early=None, late=None):
        """A browsing session: two tabs in use while the others wait behind them.

        Samples memory early and late in the session, then returns to each
        waiting tab.
        """
        count = self.options.memory_tabs
        early = self.options.early if early is None else early
        late = self.options.late if late is None else late
        token, url = self.new_url("/start")
        browser = self.launch(exe, profile, url)
        try:
            self.open_tabs(browser, token, url, count, "/session")
            cdp = browser.cdp
            # Keyed by the last octet of each tab's address, which is its load order.
            found = {int(urlsplit(t["url"]).hostname.split(".")[3]): t["targetId"]
                     for t in cdp.call("Target.getTargets")["targetInfos"]
                     if t["type"] == "page" and "/session?" in t["url"]}
            octets = sorted(found)
            tabs = [found[o] for o in octets]
            if len(tabs) != count:
                raise CDPError(f"found {len(tabs)} of {count} tabs")
            with self.front(cdp, tabs[0]) as session:
                view = cdp.evaluate("[innerWidth, innerHeight, devicePixelRatio]",
                                    session)
            yield "memory_viewport_width", view[0], "px"
            yield "memory_viewport_height", view[1], "px"
            yield "memory_device_scale", view[2], "x"
            # Read every tab once, so each has drawn frames and tiles to reclaim.
            webgl = 0
            for target in tabs:
                with self.front(cdp, target) as session:
                    webgl += bool(cdp.evaluate("window.webgl === true", session))
                    cdp.evaluate(pages.SCROLL_SCRIPT, session)
            # The article and app tabs, if there are enough tabs to have both.
            kinds = [o % 5 for o in octets]
            active = [tabs[kinds.index(k)] for k in (0, 4) if k in kinds] or tabs[-1:]
            waiting = [t for t in tabs if t not in active] or tabs
            began = time.perf_counter()
            self.use_until(cdp, active, began + early)
            yield from self.sample_memory(browser, "memory_early")
            yield from self.sample_gpu(browser, "memory_early")
            cpu, wall = browser.tree.cpu_seconds(), time.perf_counter()
            self.use_until(cdp, active, began + late)
            used = browser.tree.cpu_seconds() - cpu
            yield ("memory_session_cpu",
                   100 * used / (time.perf_counter() - wall) / os.cpu_count(), "percent")
            yield from self.sample_memory(browser, "memory_late")
            yield from self.sample_gpu(browser, "memory_late")
            # Return to the waiting tabs, oldest first, as reclaimed state is rebuilt.
            switches, scrolls = [], []
            for target in waiting:
                start = time.perf_counter()
                with self.front(cdp, target) as session:
                    switches.append((time.perf_counter() - start) * 1000)
                    scrolls.append(cdp.evaluate(pages.SCROLL_SCRIPT, session))
            yield "memory_tab_switch_median", statistics.median(switches), "ms"
            yield "memory_tab_switch_max", max(switches), "ms"
            yield "memory_scroll_frame_p95", statistics.median(scrolls), "ms"
            yield "memory_webgl_tabs", webgl, "tabs"
            browser.quit()
        finally:
            browser.close()

    @contextlib.contextmanager
    def front(self, cdp, target):
        """Bring a tab to the front, wait for its second frame and attach to it."""
        session = cdp.call("Target.attachToTarget", {
            "targetId": target, "flatten": True})["sessionId"]
        try:
            cdp.call("Target.activateTarget", {"targetId": target})
            cdp.evaluate("new Promise(done => requestAnimationFrame("
                         "() => requestAnimationFrame(() => done())))", session)
            yield session
        finally:
            cdp.call("Target.detachFromTarget", {"sessionId": session})

    def use_until(self, cdp, tabs, deadline):
        """Alternate between tabs, scrolling and working, until the deadline."""
        turn = 0
        while time.perf_counter() < deadline:
            with self.front(cdp, tabs[turn % len(tabs)]) as session:
                cdp.evaluate(f"tick(); scrollTo(0, {turn * 700 % 4200})", session)
                time.sleep(max(0, min(10, deadline - time.perf_counter())))
            turn += 1

    def sample_gpu(self, browser, prefix):
        totals = gpu_memory(self.backend.gpu_counters(), browser.tree.pids())
        if totals is None:
            print("warning: no GPU memory counters for this browser", file=sys.stderr)
            return
        for key, value in totals.items():
            yield f"{prefix}_gpu_{key}", value / 2**20, "MiB"

    def canvas(self, exe, profile):
        token, url = self.new_url("/start")
        browser = self.launch(exe, profile, url)
        try:
            cdp = browser.connect()
            self.await_page(browser, token, url)
            result = cdp.evaluate(CANVAS_SCRIPT, browser.session(f"id={token}"))
            for key in ("formats", "reads", "mismatches", "noised"):
                yield f"canvas_{key}", result[key], "count"
            for key in ("read_1px_us", "read_512px_us"):
                yield f"canvas_{key}", result[key], "us"
            browser.quit()
        finally:
            browser.close()

    def newsite(self, exe, profile):
        """Like load, but every navigation goes to a site not yet visited."""
        yield from self.load(exe, profile, "newsite", new_sites=True)

    def load(self, exe, profile, name="page", new_sites=False):
        token, url = self.new_url("/start")
        browser = self.launch(exe, profile, url)
        try:
            cdp = browser.connect()
            self.await_page(browser, token, url)
            session = browser.session(f"id={token}")
            cdp.call("Network.enable", session=session)
            cdp.call("Network.setCacheDisabled", {"cacheDisabled": True}, session)
            time.sleep(self.options.settle)
            timings = []
            for index in range(self.options.navigations):
                # One loopback address per navigation makes each a new site.
                if new_sites:
                    time.sleep(2)  # as a user would, giving a spare time to start
                token, url = self.new_url(
                    "/load", f"127.0.0.{index + 2}" if new_sites else "127.0.0.1")
                self.navigate(browser, session, url)
                self.await_page(browser, token, url)
                timings.append(cdp.evaluate(TIMINGS_SCRIPT, session))
            for key, metric in (("dcl", "dom_content_loaded"),
                                ("load", "load"),
                                ("fcp", "first_contentful_paint")):
                values = [t[key] for t in timings if t.get(key) is not None]
                if values:
                    yield f"{name}_{metric}", statistics.median(values), "ms"
                if len(values) < len(timings):
                    states = sorted({t["visibility"] for t in timings})
                    print(f"warning: {name}_{metric} missing from {len(timings) - len(values)}"
                          f" of {len(timings)} navigations (tab {', '.join(states)})",
                          file=sys.stderr)
            if new_sites:
                browser.quit()
                return
            point = cdp.evaluate(
                "(r => ({x: r.x + r.width / 2, y: r.y + r.height / 2}))"
                "(document.getElementById('b').getBoundingClientRect())", session)
            for index in range(self.options.clicks):
                for kind in ("mousePressed", "mouseReleased"):
                    cdp.call("Input.dispatchMouseEvent", {
                        "type": kind, "button": "left", "clickCount": 1, **point}, session)
                cdp.evaluate(
                    "new Promise(done => { const wait = () => inputTimes.length > "
                    f"{index} ? done() : setTimeout(wait, 5); wait(); }})", session)
            latency = sorted(cdp.evaluate("inputTimes", session))
            yield "input_to_paint_median", statistics.median(latency), "ms"
            yield ("input_to_paint_p95",
                   latency[math.ceil(len(latency) * 0.95) - 1], "ms")
            yield ("script_workload",
                   cdp.evaluate("scriptWorkload().ms", session, 180), "ms")
            self.details[str(exe)] = browser_details(cdp)
            browser.quit()
        finally:
            browser.close()

    def webui(self, exe, profile):
        """Time the first open of each internal page, one new profile per page."""
        for page in self.options.pages:
            token, url = self.new_url("/start")
            browser = self.launch(exe, Path(profile, page), url)
            try:
                self.await_page(browser, token, url)
                cdp = browser.connect()
                session = browser.session(f"id={token}")
                # Keep start-up work out of the measurement.
                time.sleep(self.options.settle)
                self.navigate(browser, session, f"chrome://{page}/")
                # Chromium's error page has a different host.
                self.wait_for(browser, session, f"chrome://{page}/",
                              f"location.host === {json.dumps(page)}"
                              " && document.readyState === 'complete'")
                timing = cdp.evaluate(TIMINGS_SCRIPT, session)
                name = "webui_" + re.sub(r"\W+", "_", page)
                yield f"{name}_dom_content_loaded", timing["dcl"], "ms"
                yield f"{name}_load", timing["load"], "ms"
                if timing["fcp"] is None:
                    print(f"warning: {page} reported no first contentful paint",
                          file=sys.stderr)
                else:
                    yield f"{name}_first_contentful_paint", timing["fcp"], "ms"
                time.sleep(1)  # let the renderer's histograms reach the browser
                histograms = cdp.call("Browser.getHistograms", {
                    "query": "WebUIBundledCodeCacheFetcher.DidReceiveCachedCode"})
                # A boolean histogram's sum is the number of true samples.
                yield (f"{name}_bundled_caches",
                       sum(h["sum"] for h in histograms["histograms"]), "scripts")
                browser.quit()
            finally:
                browser.close()

    def version(self, exe):
        """CDP version and GPU, for runs that skipped the load scenario."""
        if str(exe) not in self.details:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
                browser = self.launch(exe, profile, "about:blank")
                try:
                    cdp = browser.connect()
                    self.details[str(exe)] = browser_details(cdp)
                    browser.quit()
                finally:
                    browser.close()
        return self.details[str(exe)]


def browser_details(cdp):
    """Version, GPU devices and the graphics path the browser actually uses."""
    gpu = cdp.call("SystemInfo.getInfo")["gpu"]
    return {"cdp": cdp.call("Browser.getVersion"),
            "gpu": [d.get("deviceString") for d in gpu["devices"]],
            "gl_renderer": gpu.get("auxAttributes", {}).get("glRenderer"),
            "gpu_features": gpu.get("featureStatus")}


def gpu_memory(text, pids):
    """Sum gpu_counters() output over pids. None if none of them is listed."""
    totals, found = {"dedicated": 0, "shared": 0}, False
    for line in text.splitlines():
        match = re.fullmatch(r"pid_(\d+)_\S* (\d+) (\d+)", line.strip())
        if match and int(match[1]) in pids:
            found = True
            totals["dedicated"] += int(match[2])
            totals["shared"] += int(match[3])
    return totals if found else None


def total_memory(processes, types):
    """Add up per-process memory, overall and by the browser's process type."""
    totals = {"process_count": len(processes),
              # Processes the browser reports that the tree tracking missed.
              "untracked_processes": len(set(types) - set(processes))}
    for key in ("working_set", "private_bytes", "private_working_set"):
        if all(key in p for p in processes.values()):
            totals[key] = sum(p[key] for p in processes.values())
    for pid, memory in processes.items():
        kind = types.get(pid, "unlisted")
        totals[f"{kind}_process_count"] = totals.get(f"{kind}_process_count", 0) + 1
        for key in ("private_bytes", "private_working_set"):
            if key in totals:
                totals[f"{kind}_{key}"] = totals.get(f"{kind}_{key}", 0) + memory[key]
    return totals


def summarise(samples):
    groups = {}
    for s in samples:
        groups.setdefault((s["browser"], s["metric"], s["unit"]), []).append(s["value"])
    return [{"browser": b, "metric": m, "unit": u, "n": len(v),
             "median": statistics.median(v), "mean": statistics.fmean(v),
             "stdev": statistics.stdev(v) if len(v) > 1 else 0.0,
             "min": min(v), "max": max(v)}
            for (b, m, u), v in groups.items()]


def write_results(directory, result):
    result["summary"] = summarise(result["samples"])
    (directory / "results.json").write_text(json.dumps(result, indent=2), "utf-8")
    system = result["system"]
    context = ["os", "os_build", "cpu", "logical_cpus", "ram_bytes", "power_plan"]
    with open(directory / "samples.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["browser", "version", "scenario", "iteration", "metric",
                         "value", "unit", *context])
        for s in result["samples"]:
            browser = result["browsers"][s["browser"]]
            writer.writerow([
                s["browser"], browser.get("file_version") or
                browser.get("cdp", {}).get("product"), s["scenario"], s["iteration"],
                s["metric"], s["value"], s["unit"], *(system.get(k) for k in context)])


def git(*args):
    try:
        return subprocess.run(
            ["git", "-C", str(Path(__file__).parent), *args], capture_output=True,
            text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def labelled(value):
    label, separator, rest = value.partition("=")
    if not separator or not re.fullmatch(r"[\w.-]+", label) or not rest:
        raise argparse.ArgumentTypeError("expected LABEL=VALUE")
    return label, rest


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def run(options, backend):
    browsers = dict(options.browser)
    if len(browsers) != len(options.browser):
        sys.exit("browser labels must be unique")
    for label, path in browsers.items():
        browsers[label] = Path(path).resolve()
        if not browsers[label].is_file():
            sys.exit(f"{label}: no such executable: {path}")
    label_args = {label: [] for label in browsers}
    for label, arg in options.browser_arg_for:
        if label not in label_args:
            sys.exit(f"--browser-arg-for: no browser labelled {label}")
        label_args[label].append(arg)
    for arg in [*options.browser_arg, *(a for _, a in options.browser_arg_for)]:
        if arg.startswith(FORBIDDEN_ARGS):
            sys.exit(f"{arg} is managed by the benchmark and cannot be overridden")
    if max(*options.tabs, options.memory_tabs) > 253:
        sys.exit("--tabs and --memory-tabs cannot exceed 253")
    commits = dict(options.commit)
    started = datetime.datetime.now(datetime.timezone.utc)
    output = Path(options.output or
                  f"benchmark-results/{started:%Y%m%dT%H%M%SZ}").resolve()
    output.mkdir(parents=True, exist_ok=False)
    system = {**backend.system_info(), "logical_cpus": os.cpu_count(),
              "python": platform.python_version()}
    result = {
        "schema": SCHEMA, "started": started.isoformat(), "complete": False,
        "harness_commit": git("rev-parse", "HEAD"),
        "harness_dirty": bool(git("status", "--porcelain", "--", ".")),
        "system": system,
        "settings": {
            "workload_sha256": pages.workload_hash(), "browser_args": BROWSER_ARGS,
            "extra_browser_args": options.browser_arg,
            **{k: getattr(options, k) for k in (
                "iterations", "scenarios", "tabs", "settle", "startup_settle",
                "idle_seconds", "navigations", "clicks")},
            **({"pages": options.pages} if "webui" in options.scenarios else {}),
            **({"memory_tabs": options.memory_tabs, "early": options.early,
                "late": options.late, "warmup": options.warmup,
                "memory_workload_sha256": pages.workload_hash(pages.EXTRA_ROUTES)}
               if "memory" in options.scenarios else {})},
        "browsers": {label: {"executable": path.name, "commit": commits.get(label),
                             "args": label_args[label]}
                     for label, path in browsers.items()},
        "samples": [],
    }
    server = pages.Server()
    runner = Run(options, backend, server)
    try:
        if options.warmup and "memory" in options.scenarios:
            # In earlier runs the first multi-tab load was slower and used more
            # memory, so load one session and discard it.
            print("warm-up: memory (discarded)", flush=True)
            label = next(iter(browsers))
            runner.label_args = label_args[label]
            profile = tempfile.mkdtemp(prefix="helium-bench-")
            try:
                list(runner.memory(browsers[label], profile, early=0, late=0))
            finally:
                remove_profile(profile)
        for iteration in range(1, options.iterations + 1):
            # Alternate the order so drift and cache effects do not favour one.
            order = list(browsers)
            if iteration % 2 == 0:
                order.reverse()
            for scenario in options.scenarios:
                for label in order:
                    print(f"iteration {iteration}/{options.iterations}: "
                          f"{scenario} [{label}]", flush=True)
                    runner.label_args = label_args[label]
                    profile = tempfile.mkdtemp(prefix="helium-bench-")
                    try:
                        for metric, value, unit in getattr(runner, scenario)(
                                browsers[label], profile):
                            result["samples"].append({
                                "browser": label, "scenario": scenario,
                                "iteration": iteration, "metric": metric,
                                "value": round(value, 3), "unit": unit})
                    finally:
                        remove_profile(profile)
                    write_results(output, result)
        # Read binaries only now, so hashing cannot warm the first startup.
        for label, path in browsers.items():
            result["browsers"][label].update(
                file_version=backend.file_version(path), sha256=sha256(path),
                **runner.version(path))
        result["complete"] = True
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        server.close()
        write_results(output, result)
    print_table(result)
    print(f"\nResults: {output}")
    return result


def print_table(result):
    labels = list(result["browsers"])
    medians = {(r["browser"], r["metric"]): r for r in result["summary"]}
    metrics = dict.fromkeys(r["metric"] for r in result["summary"])
    header = f"{'metric (median)':34}{'unit':>10}" + "".join(f"{x:>14}" for x in labels)
    print("\n" + header + "".join(f"{x + ' vs ' + labels[0]:>20}" for x in labels[1:]))
    for metric in metrics:
        rows = [medians.get((label, metric)) for label in labels]
        unit = next(r["unit"] for r in rows if r)
        line = f"{metric:34}{unit:>10}" + "".join(
            f"{r['median']:14.2f}" if r else f"{'-':>14}" for r in rows)
        for r in rows[1:]:
            base = rows[0]
            line += (f"{100 * (r['median'] / base['median'] - 1):+19.1f}%"
                     if r and base and base["median"] else f"{'-':>20}")
        print(line)


def compare(options):
    """Merge result files, refusing mismatched machines or workloads."""
    merged, first = {"browsers": {}, "summary": []}, None
    for path in options.results:
        result = json.loads(Path(path).read_text("utf-8"))
        key = (result.get("schema"),
               {k: result["system"].get(k) for k in (
                    "os_build", "cpu", "logical_cpus", "ram_bytes", "power_plan")},
               {k: v for k, v in result["settings"].items()
                if k not in ("iterations", "scenarios")})
        if not result["complete"]:
            print(f"warning: {path} is an incomplete run", file=sys.stderr)
        if first and key != first and not options.force:
            sys.exit(f"{path}: system or workload differs from {options.results[0]} "
                     "(use --force to compare anyway)")
        first = first or key
        duplicate = set(result["browsers"]) & set(merged["browsers"])
        if duplicate:
            sys.exit(f"{path}: duplicate browser label(s): {', '.join(duplicate)}")
        merged["browsers"].update(result["browsers"])
        merged["summary"] += result["summary"]
    print_table(merged)


def parser():
    top = argparse.ArgumentParser(description=__doc__)
    commands = top.add_subparsers(dest="command", required=True)
    r = commands.add_parser("run", help="measure one or more browsers")
    r.add_argument("--browser", type=labelled, action="append", required=True,
                   metavar="LABEL=EXE", help="repeat per build; first is the baseline")
    r.add_argument("--commit", type=labelled, action="append", default=[],
                   metavar="LABEL=TEXT", help="record the commits a build came from")
    r.add_argument("--iterations", type=positive, default=5)
    r.add_argument("--scenarios", nargs="+", choices=ALL_SCENARIOS,
                   default=list(SCENARIOS))
    r.add_argument("--tabs", type=positive, nargs="+", default=[5, 10, 20])
    r.add_argument("--memory-tabs", type=positive, default=10,
                   help="tabs in the memory scenario; above 5 exercises frame eviction")
    r.add_argument("--warmup", action="store_true",
                   help="memory scenario: run one discarded session first")
    r.add_argument("--early", type=float, default=60,
                   help="memory scenario: seconds of use before the first sample")
    r.add_argument("--late", type=float, default=330,
                   help="memory scenario: seconds of use before the second sample")
    r.add_argument("--settle", type=float, default=30,
                   help="seconds from the last page load to idle and tab memory, and before "
                        "load tests")
    r.add_argument("--startup-settle", type=float, default=3,
                   help="seconds the browser stays open after a timed start")
    r.add_argument("--idle-seconds", type=float, default=60,
                   help="CPU measurement window")
    r.add_argument("--navigations", type=positive, default=5)
    r.add_argument("--clicks", type=positive, default=30)
    r.add_argument("--browser-arg", action="append", default=[],
                   help="extra switch for every browser, e.g. --browser-arg=--foo")
    r.add_argument("--browser-arg-for", type=labelled, action="append", default=[],
                   metavar="LABEL=SWITCH", help="extra switch for one build")
    r.add_argument("--pages", nargs="+", default=list(WEBUI_PAGES),
                   help="hosts of the chrome:// pages opened by the webui scenario")
    r.add_argument("--output", help="new directory for results")
    c = commands.add_parser("compare", help="tabulate saved results.json files")
    c.add_argument("results", nargs="+")
    c.add_argument("--force", action="store_true")
    return top


def main(argv=None, backend=None):
    options = parser().parse_args(argv)
    if options.command == "compare":
        compare(options)
        return
    if backend is None:
        if sys.platform != "win32":
            sys.exit("'run' requires Windows")
        import winproc as backend
    return run(options, backend)


if __name__ == "__main__":
    main()
