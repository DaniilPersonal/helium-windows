#!/usr/bin/env python3
"""Test the proposed memory flags on one Windows build. See README.md."""
import argparse

import bench

ENABLE, DISABLE = "--enable-features=", "--disable-features="
VARIANTS = {
    "baseline": [],
    "webgl": [ENABLE + "WebGLDiscardBackBuffer,WebGLDeleteBuffersInBackground"],
    "tiles": [ENABLE + "ReclaimPrepaintTilesWhenIdle"],
    "frames": [DISABLE + "ScalableFrameEviction"],
    "driver": [ENABLE + "ANGLETrimMemoryOnIdle"],
    "spare": [ENABLE + "KillSpareRenderOnMemoryPressure"],
    "heap": ["--js-flags=--memory-reducer-limit-based"],
}


def combine(arguments):
    """Join repeated switches: Chromium only honours the last copy of each."""
    merged = {}
    for argument in arguments:
        name, value = argument.split("=", 1)
        merged.setdefault(name, []).append(value)
    return [f"{name}={','.join(values)}" for name, values in merged.items()]


VARIANTS["all"] = combine([a for args in VARIANTS.values() for a in args])


def arguments(exe, variants, extra):
    """Build the bench.py command line. Baseline is always first."""
    result = ["run", "--scenarios", "memory"]
    for label in dict.fromkeys(["baseline", *variants]):
        result += ["--browser", f"{label}={exe}"]
        for argument in VARIANTS[label]:
            result += ["--browser-arg-for", f"{label}={argument}"]
    return result + extra


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Other options, such as --iterations, are passed to bench.py run.")
    parser.add_argument("exe", help="chrome.exe of the build to test")
    parser.add_argument("--variants", nargs="+", choices=list(VARIANTS),
                        default=list(VARIANTS))
    options, extra = parser.parse_known_args(argv)
    bench.main(arguments(options.exe, options.variants, extra))


if __name__ == "__main__":
    main()
