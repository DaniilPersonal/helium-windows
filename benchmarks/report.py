#!/usr/bin/env python3
"""Summarise a hosted-runner flag screen as Markdown. See README.md."""
import argparse
import json
from pathlib import Path

import flags

# The machine being approximated (from its own results.json and owner).
LAPTOP = {"OS": "Windows 11 (26300)", "CPU": "i7-1360P", "Logical CPUs": "16",
          "RAM GiB": "15.7", "Display": "2560x1440", "GPU": "Intel Iris Xe",
          "ANGLE": "D3D11 on Iris Xe"}
# Whether a runner without a GPU can judge each variant's effect.
JUDGEABLE = {"heap": "yes", "tiles": "partly", "renderer": "partly"}
SOFTWARE = ("basic render", "swiftshader", "warp", "llvmpipe")


def report(data, display):
    """Return the Markdown for one results.json."""
    system = data["system"]
    browser = data["browsers"].get("baseline", {})
    renderer = browser.get("gl_renderer") or "unknown"
    values = {(r["browser"], r["metric"]): r["median"] for r in data["summary"]}
    viewport = [values.get(("baseline", f"memory_{k}"))
                for k in ("viewport_width", "viewport_height", "device_scale")]
    software = any(name in renderer.lower() for name in SOFTWARE)
    actual = {
        "OS": system.get("os"), "CPU": system.get("cpu"),
        "Logical CPUs": system.get("logical_cpus"),
        "RAM GiB": f"{system['ram_bytes'] / 2**30:.1f}" if "ram_bytes" in system
        else None,
        "Display": display, "GPU": ", ".join(browser.get("gpu") or []) or None,
        "ANGLE": renderer}
    lines = ["## Memory flag screen (hosted runner)", "",
             "| Hardware | Laptop | Runner |", "| --- | --- | --- |"]
    lines += [f"| {k} | {v} | {actual[k] or 'unknown'} |" for k, v in LAPTOP.items()]
    lines += ["", "Viewport (width, height, scale): "
              + ", ".join("unknown" if v is None else f"{v:g}" for v in viewport),
              f"GPU features: {browser.get('gpu_features') or 'unknown'}", ""]
    if software:
        lines += ["**GPU-dependent results are indicative only: software rendering.** "
                  "Speed results are too.", ""]
    elif renderer == "unknown":
        lines += ["**Renderer unknown: treat GPU-dependent results as indicative.**", ""]
    if not data.get("complete"):
        return "\n".join(lines + [f"**Run incomplete:** {data.get('error')}", ""])

    lines += ["Change in MiB against the mean of two baselines (noise is their "
              "difference).", "",
              "| Variant | Judgeable here | Renderer memory | GPU-dependent | Speed |",
              "| --- | --- | --- | --- | --- |"]
    prefix = "indicative: " if software or renderer == "unknown" else ""
    for label, row in flags.verdicts(data["summary"]).items():
        def cell(group, metric):
            change = row["changes"].get(metric)
            word = "saving" if row[group] else "no saving"
            return word if change is None else f"{word} ({change:+.0f})"
        lines.append(
            f"| {label} | {JUDGEABLE.get(label, 'no')} "
            f"| {cell('renderer', flags.RENDERER[0])} "
            f"| {prefix}{cell('gpu', flags.GPU[0])} "
            f"| {'slower' if row['slower'] else 'ok'} |")
    noise = [f"{name} {abs(values[('baseline', m)] - values[('control', m)]):.0f}"
             for name, m in (("renderer", flags.RENDERER[0]), ("total", flags.GPU[0]))
             if ("baseline", m) in values and ("control", m) in values]
    lines += ["", f"Baseline noise, MiB: {', '.join(noise) or 'unknown'}. "
              f"WebGL tabs: {values.get(('baseline', 'memory_webgl_tabs'), 'unknown')}.",
              "One run per variant: shortlist only, then validate on the laptop.", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", help="results.json from flags.py")
    parser.add_argument("--display", default="unknown", help="actual screen size")
    options = parser.parse_args(argv)
    print(report(json.loads(Path(options.results).read_text("utf-8")), options.display))


if __name__ == "__main__":
    main()
