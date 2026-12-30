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


# Screening tests single flags. "spare" needs memory pressure and "all" cannot
# attribute a saving, so both are left to --validate or --variants.
QUICK = [label for label in VARIANTS if label not in ("spare", "all")]
# --short screens the same flags in two groups: fewer runs, same intervals.
SHORT = ["gpu", "renderer"]
for group, members in zip(SHORT, (("webgl", "driver", "frames"), ("tiles", "heap"))):
    VARIANTS[group] = combine([a for m in members for a in VARIANTS[m]])
# A second baseline, run last: its difference from the first shows the noise.
CONTROL = "control"
# Smallest saving worth five-run validation, in MiB.
FLOOR = 10
# Renderer process memory depends little on the GPU. The rest does.
RENDERER = ["memory_late_renderer_private_working_set",
            "memory_late_renderer_private_bytes"]
GPU = ["memory_late_private_working_set", "memory_late_private_bytes",
       "memory_late_gpu_private_working_set", "memory_late_gpu_shared"]
SPEED = ["memory_tab_switch_max", "memory_scroll_frame_p95"]


def arguments(exe, variants, extra, iterations=1):
    """Build the bench.py command line. Baseline is always first."""
    result = ["run", "--scenarios", "memory", "--warmup",
              "--iterations", str(iterations)]
    labels = list(dict.fromkeys(["baseline", *variants]))
    if iterations == 1:
        labels.append(CONTROL)
    for label in labels:
        result += ["--browser", f"{label}={exe}"]
        for argument in VARIANTS.get(label, []):
            result += ["--browser-arg-for", f"{label}={argument}"]
    return result + extra


def verdicts(summary):
    """Compare each screened variant with the mean of the two baseline runs.

    Returns {label: {"renderer": saves, "gpu": saves, "slower": bool,
    "changes": {metric: MiB}}}. A group saves if one of its metrics falls by more
    than the noise. Slower means a speed metric is over 20% worse than the slower
    baseline.
    """
    values = {(r["browser"], r["metric"]): r["median"] for r in summary}
    result = {}
    for label in dict.fromkeys(r["browser"] for r in summary):
        if label in ("baseline", CONTROL):
            continue
        row = {"renderer": False, "gpu": False, "slower": False, "changes": {}}
        for group, metrics in (("renderer", RENDERER), ("gpu", GPU)):
            for metric in metrics:
                base = [values.get((b, metric)) for b in ("baseline", CONTROL)]
                value = values.get((label, metric))
                if None in base or value is None:
                    continue
                change = row["changes"][metric] = value - sum(base) / 2
                row[group] |= -change > max(abs(base[0] - base[1]), FLOOR)
        for metric in SPEED:
            base = [values.get((b, metric)) for b in ("baseline", CONTROL)]
            value = values.get((label, metric))
            if None not in base and value is not None:
                row["slower"] |= value > 1.2 * max(base)
        result[label] = row
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Other options, such as --iterations, are passed to bench.py run.")
    parser.add_argument("exe", help="chrome.exe of the build to test")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=QUICK,
                       help="screen with one run each (default: all but spare)")
    group.add_argument("--short", action="store_true",
                       help="screen the flags as two groups, gpu and renderer")
    group.add_argument("--validate", nargs="+", choices=list(VARIANTS),
                       help="five runs each, for promising candidates")
    options, extra = parser.parse_known_args(argv)
    screened = SHORT if options.short else options.variants
    result = bench.main(arguments(options.exe, options.validate or screened,
                                  extra, 5 if options.validate else 1))
    if result and not options.validate and "--iterations" not in extra:
        print("\nScreening verdict (change from mean baseline, MiB):")
        for label, row in verdicts(result["summary"]).items():
            saved = [name for name in ("renderer", "gpu") if row[name]]
            verdict = ("no saving" if not saved else
                       "slower" if row["slower"] else "shortlist")
            print(f"{label:8} {verdict:10} {'+'.join(saved):12}" + "".join(
                f" {m.removeprefix('memory_late_')} {v:+.0f}"
                for m, v in row["changes"].items()))


if __name__ == "__main__":
    main()
