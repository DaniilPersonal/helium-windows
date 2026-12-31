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

## First open of internal pages

The `webui` scenario is opt-in. For each page it starts a new profile, waits `--settle` seconds, then navigates the tab to `chrome://PAGE/`. To measure the effect of the bundled code cache, run one fork build with the cache on and off:

```powershell
python benchmarks\bench.py run `
  --browser off=C:\bench\fork\chrome.exe `
  --browser on=C:\bench\fork\chrome.exe `
  --browser-arg-for off=--disable-features=WebUIBundledCodeCache `
  --scenarios webui --iterations 10 `
  --commit "off=windows:WINDOWS_SHA browser:BROWSER_SHA" `
  --commit "on=windows:WINDOWS_SHA browser:BROWSER_SHA"
```

With the default pages this takes roughly an hour. `--pages` selects others.

- `webui_PAGE_dom_content_loaded`, `_load` and `_first_contentful_paint` count from the start of the navigation. They do not show when late-loading content finishes.
- `webui_PAGE_bundled_caches` counts script caches handed to renderers since launch. Expect 0 with the feature off. Chromium 159 generates caches for side panels and shared resources only, so expect 0 for `settings`, `history`, `downloads` and `extensions`. Their timings are controls, and any difference there is noise.
- If `bookmarks-side-panel.top-chrome` also shows 0 with the feature on, the cache is not working, or the histogram did not arrive. Confirm with a startup trace of the `disabled-by-default-v8.compile` category.

## Memory flags

Tests flags on one build during a simulated browsing session. Flags are launch switches, so any Chromium 159 build works and nothing is compiled.

Screen first, about 45 minutes (estimated):

```powershell
python benchmarks\flags.py C:\bench\fork\chrome.exe
```

Or screen in two groups, about 25 minutes (estimated), with the same measurement intervals:

```powershell
python benchmarks\flags.py C:\bench\fork\chrome.exe --short
```

`gpu` is `webgl`, `driver` and `frames`; `renderer` is `tiles` and `heap`. Screen the members of a shortlisted group with `--variants`. A group can hide a saving if one of its flags offsets another.

The full screen runs a discarded warm-up, `baseline`, each single flag except `spare`, then `control` (a second baseline). It ends with a verdict per flag: `shortlist` if any `memory_late_*` total falls below the mean of the two baselines by more than their difference (at least 10 MiB) and neither tab switching nor scrolling is over 20% slower. One run only shortlists. Validate with five runs each (about 100 minutes for two plus the baseline):

```powershell
python benchmarks\flags.py C:\bench\fork\chrome.exe --validate webgl tiles
```

To check that the script works, add `--early 10 --late 30`. Do not judge flags from it: tile and frame reclaim wait five minutes.

Leave the machine alone and the browser window uncovered. Each run loads `--memory-tabs` (10) tabs, two each of an article, image feed, WebGL map, canvas dashboard and script-heavy app, and reads each once. It then alternates between an article and an app tab while the rest wait, and finally returns to the waiting tabs.

| Variant | Flag |
| --- | --- |
| `webgl` | `WebGLDiscardBackBuffer`, `WebGLDeleteBuffersInBackground` |
| `tiles` | `ReclaimPrepaintTilesWhenIdle` |
| `frames` | disables `ScalableFrameEviction` |
| `driver` | `ANGLETrimMemoryOnIdle` |
| `heap` | `--js-flags=--memory-reducer-limit-based` |
| `spare` | `KillSpareRenderOnMemoryPressure` (not screened) |
| `all` | all of the above (not screened) |

| Metric | Meaning |
| --- | --- |
| `memory_early_*`, `memory_late_*` | Memory after `--early` (60) and `--late` (330) seconds of use. |
| `*_gpu_dedicated`, `*_gpu_shared` | GPU memory of the process tree, as in Task Manager. |
| `memory_session_cpu` | CPU between the two samples. |
| `memory_tab_switch_*` | Time from switching to a waiting tab until its second frame. |
| `memory_scroll_frame_p95` | 95th percentile frame interval while scrolling. It does not detect blank areas, so also scroll by hand. |
| `memory_webgl_tabs` | WebGL tabs, 2 expected. At 0, the WebGL results do not apply. |

Adopt a flag only after validation, if `memory_late_*` falls by more than the run-to-run spread (`stdev`) without slower switching or scrolling. `spare` acts only when Windows reports memory pressure. The pages are generated and play no video: confirm a winner with your own tabs.

### On a GitHub-hosted runner

[memory-screen.yml](../.github/workflows/memory-screen.yml) screens an existing build artifact on a free `windows-2025` runner. It compiles nothing. Push a tag `memory-screen/smoke-1`, `memory-screen/short-1` or `memory-screen/full-1` (new number each time). Once the workflow is on `main`, it can also be dispatched. The job summary compares hardware and verdicts; `memory-screen-results` holds the raw files.

Other tags compare the same build with and without a change, using the switches in the workflow: `features-N` (trial-only startup features together), `f1-N` to `f4-N` (one at a time) and `spare-N` (no spare renderer). `webgl-N` runs five-run validation of that flag. `canvas-N` checks that canvas noise is the same for partial and full reads.

The runner has no GPU and runs Windows Server, so only renderer memory is a usable result. GPU memory and speed are indicative. Confirm every shortlisted flag on the laptop.

## Before measuring

- Plug in, pick one power plan, close other apps, and pause Windows Update and antivirus scans.
- Keep the same display, scaling and `--browser-arg` values for both builds.
- Compare builds made with the same build arguments. A local unsigned build may differ from the stock release in optimisation settings, which affects results independently of fork changes.

## What is measured

| Metric | Meaning |
| --- | --- |
| `startup_fresh_profile` | Process start to the page's first frame after load (`requestAnimationFrame`), new profile. The frame may not be on screen yet. |
| `startup_warm` | The same with an existing profile and warm file cache. |
| `idle_cpu` | Share of total CPU over 60 s with one static page, after 30 s. |
| `idle_late_*` | The `idle_*` memory metrics again, after the CPU window. |
| `idle_*`, `tabs_N_*` | Memory summed over the whole process tree, in MiB, with 1 or N tabs. Each tab has its own loopback address (`127.0.0.2` upwards), so it is a separate site with its own renderer. `tabs_N_renderer_count` also counts extension and spare renderers. A tab is complete when its script sets a flag that the tool polls over DevTools. `tabs_N_painted_tabs` says how many also painted; memory from runs where it is below N may be understated. |
| `*_sample_age` | Seconds from process start to the memory reading. |
| `*_<type>_*` | Count and private memory per process type (browser, renderer, GPU, utility). `unlisted` processes are in the tree but not in the browser's list. |
| `*_untracked_processes` | Processes the browser lists that the tool did not measure. Expect 0. |
| `page_*` | DOMContentLoaded, load and first contentful paint of a local page, cache disabled. |
| `input_to_paint_*` | Time from a synthetic click to the next frame. Includes the wait for vsync. |
| `script_workload` | Time for a fixed JavaScript and layout task. |

Use `private_working_set` for memory where present (Task Manager's figure). `private_bytes` is committed memory. `working_set` counts shared pages once per process, so it overstates the total.

`idle_*` and `tabs_N_*` are both read `--settle` seconds after the last page is ready, on a new profile, so both include first-run background work. Their pages differ: the idle page is nearly empty, while each tab page holds text, a canvas and JavaScript data. For a like-for-like series, add one tab: `--tabs 1 5 10 20`.

`private_working_set` counts only memory currently in RAM, and Windows or the browser can trim it at any time. It can fall while `private_bytes` stays level, so read the two together.

Runs made before `schema` 2 read idle memory later, and `compare` refuses to mix them with newer ones.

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
