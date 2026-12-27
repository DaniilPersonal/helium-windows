# Windows benchmark

Compares stock Helium with the fork on one machine. Needs Windows 10 or 11 and Python 3.9 or newer. No packages to install, and nothing is compiled.

## Run

Use the portable ZIP of both builds, so neither is installed or updates an existing install. The stock ZIP is on the [Helium releases page](https://github.com/imputnet/helium-windows/releases) (`helium_VERSION_x64-windows.zip`). Extract each to its own folder. Match the Chromium version and architecture.

In PowerShell, from the repository root:

```powershell
python benchmarks\bench.py run `
  --browser stock=C:\bench\stock\chrome.exe `
  --browser fork=C:\bench\fork\chrome.exe `
  --commit "fork=windows:WINDOWS_SHA browser:BROWSER_SHA"
```

The first `--browser` is the baseline. The defaults take 5 iterations, alternating which build goes first, and should need roughly 50 minutes for two builds. Browser windows open and close on their own, so leave the machine alone.

A short check that everything works:

```powershell
python benchmarks\bench.py run --browser fork=C:\bench\fork\chrome.exe `
  --iterations 1 --tabs 5 --settle 5 --idle-seconds 10
```

Results go to `benchmark-results\TIMESTAMP\`:

- `results.json`: samples, median/mean/stdev/min/max, browser version and SHA-256, system specs, settings.
- `samples.csv`: one row per measurement, with version and system specs.

A failed run keeps the samples collected so far and is marked `"complete": false`. A failed navigation also prints, and saves under `error`, the net error, open tabs, page state (including the browser's error page and visibility) and recent server requests.

To compare saved runs (labels must differ between files):

```powershell
python benchmarks\bench.py compare a\results.json b\results.json
```

It refuses files with a different machine, power plan or settings unless you pass `--force`.

## Before measuring

- Plug in, pick one power plan, close other apps, and pause Windows Update and antivirus scans.
- Keep the same display, scaling and `--browser-arg` values for both builds.
- Compare builds made with the same build arguments. A local unsigned build may differ from the stock release in optimisation settings, which affects results independently of fork changes.

## What is measured

| Metric | Meaning |
| --- | --- |
| `startup_fresh_profile` | Process start to first painted page, new profile. |
| `startup_warm` | The same with an existing profile and warm file cache. |
| `idle_cpu` | Share of total CPU over 60 s with one static page, after 30 s. |
| `idle_*`, `tabs_N_*` | Memory summed over the whole process tree, in MiB, with 1 or N tabs. Each tab has its own loopback address (`127.0.0.2` upwards), so it is a separate site with its own renderer. `tabs_N_renderer_count` also counts extension and spare renderers. |
| `page_*` | DOMContentLoaded, load and first contentful paint of a local page, cache disabled. |
| `input_to_paint_*` | Time from a synthetic click to the next frame. Includes the wait for vsync. |
| `script_workload` | Time for a fixed JavaScript and layout task. |

Use `private_working_set` for memory where present (Task Manager's figure). `private_bytes` is committed memory. `working_set` counts shared pages once per process, so it overstates the total.

### Cold startup

`startup_fresh_profile` is not a cold start, because Windows may still have the browser files cached. For a true cold start, reboot, wait a few minutes, then run one build:

```powershell
python benchmarks\bench.py run --browser fork=C:\bench\fork\chrome.exe `
  --iterations 1 --scenarios startup
```

Its `startup_fresh_profile` value is the cold, first-run time. Reboot again before measuring the other build, and repeat several times. `uptime_seconds` in the results shows how soon after boot each run started.

## Isolation and limits

- Every launch uses a temporary profile that is deleted afterwards. The tool refuses switches that would point at another profile.
- Pages are served from loopback addresses only, with no DNS or host resolver rules. The browser may still make its own background requests.
- `--no-first-run` skips Helium onboarding, so Helium services stay unconsented. Results describe that state, not a configured daily profile.
- Both builds run with a DevTools port open on loopback, and no extensions are added.
- These are small synthetic pages. Use the results to compare builds, not as absolute figures.

## Tests

```sh
python -m unittest discover -s benchmarks
```
