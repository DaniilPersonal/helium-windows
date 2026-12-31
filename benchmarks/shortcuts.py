#!/usr/bin/env python3
"""Type search shortcuts into one Windows build and record where each one goes.

Every site but the shortcut list's server is unresolvable, so no search is sent
and the tab keeps the requested URL. Takes the keyboard while it runs.
"""
import ctypes
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import bench
import pages

# Typed text and the site the shortcut has to open.
CASES = [("!w helium", "wikipedia.org"), ("!gh helium", "github.com"),
         ("!yt helium", "youtube.com"), ("!a helium", "amazon."),
         ("!hn helium", "algolia.com")]
RESOLVE = ("--host-resolver-rules=MAP * ~NOTFOUND, "
           "EXCLUDE services.helium.imput.net, EXCLUDE 127.0.0.1")
VK_CONTROL, VK_RETURN = 0x11, 0x0D
KEYUP, UNICODE = 0x2, 0x4


class _Keyboard(ctypes.Structure):
    _fields_ = [("vk", ctypes.c_ushort), ("scan", ctypes.c_ushort),
                ("flags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("extra", ctypes.c_size_t)]


class _Input(ctypes.Structure):
    # The padding makes it as large as the union's largest member, MOUSEINPUT.
    _fields_ = [("type", ctypes.c_ulong), ("ki", _Keyboard),
                ("pad", ctypes.c_ubyte * 8)]


def key(vk=0, scan=0, flags=0):
    item = _Input(1, _Keyboard(vk, scan, flags, 0, 0))
    if ctypes.windll.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(item)) != 1:
        raise OSError("SendInput failed")
    time.sleep(0.03)


def press(vk, control=False):
    if control:
        key(VK_CONTROL)
    key(vk)
    key(vk, flags=KEYUP)
    if control:
        key(VK_CONTROL, flags=KEYUP)


def focus(pids):
    """Bring the browser's window to the front."""
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(window, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
        if (pid.value in pids and user32.IsWindowVisible(ctypes.c_void_p(window))
                and user32.GetWindowTextLengthW(ctypes.c_void_p(window))):
            found.append(window)
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        raise RuntimeError("no browser window")
    press(0x12)  # Alt lets this process change the foreground window
    user32.SetForegroundWindow(ctypes.c_void_p(found[0]))
    press(0x1B)  # leave the menu that Alt may have opened
    time.sleep(0.5)


def tabs(browser):
    return [t["url"] for t in browser.cdp.call("Target.getTargets")["targetInfos"]
            if t["type"] == "page"]


def run(exe, enabled, backend, server):
    """Return {typed text: URL reached} with the services consent on or off."""
    profile = tempfile.mkdtemp(prefix="helium-shortcuts-")
    prefs = {"helium": {"completed_onboarding": True,
                        "services": {"enabled": True, "user_consented": enabled}}}
    Path(profile, "Default").mkdir()
    for name in ("Default/Preferences", "Local State"):
        Path(profile, name).write_text(json.dumps(prefs))
    result = {}
    url = server.url("/start", "shortcuts")
    browser = bench.Browser(backend, exe, profile, url, [RESOLVE])
    try:
        browser.connect()
        server.wait_ready(["shortcuts"])
        time.sleep(30)  # the shortcut list is downloaded and indexed after start
        for text, _ in CASES:
            focus(browser.tree.pids())
            press(ord("L"), control=True)
            for character in text:
                key(scan=ord(character), flags=UNICODE)
                key(scan=ord(character), flags=UNICODE | KEYUP)
            time.sleep(1)
            press(VK_RETURN)
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                reached = [u for u in tabs(browser)
                           if u.startswith("https://") and "helium" in u.lower()]
                if reached:
                    break
                time.sleep(0.5)
            result[text] = reached[-1] if reached else " ".join(tabs(browser))
            browser.cdp.call("Page.navigate", {"url": url},
                             browser.session(urlsplit(result[text]).netloc or url))
            time.sleep(2)
        browser.quit()
    finally:
        browser.close()
        bench.remove_profile(profile)
    return result


def main(exe):
    import winproc
    server = pages.Server()
    try:
        on, off = run(exe, True, winproc, server), run(exe, False, winproc, server)
    finally:
        server.close()
    failed = 0
    for text, site in CASES:
        ok = site in urlsplit(on[text]).netloc
        # Without consent there is no shortcut list: the check must notice.
        control = site not in urlsplit(off[text]).netloc
        failed += not (ok and control)
        print(f"{'pass' if ok and control else 'FAIL'} {text!r}\n"
              f"  with shortcuts: {on[text]}\n  without: {off[text]}")
    print(f"{len(CASES) - failed} of {len(CASES)} shortcuts passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
