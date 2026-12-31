# Project plan

1. Establish the two fork checkouts, pinned Windows source and manual build workflow.
2. After approval, run an unsigned x86_64 Windows baseline build and record its commits, hardware, workloads and measurements.
3. Measure targeted changes against the baseline. Verify existing functionality before considering customisation.

## Module 2.1: performance benchmarking

The tool is in [benchmarks](benchmarks/README.md), with Windows commands and metric definitions.

- [x] Harness for startup, idle RAM and CPU, 5/10/20-tab memory, page load and responsiveness, with JSON and CSV export.
- [x] Checked on Linux with stock Helium 0.23.4.1 (headless, no sandbox, `/proc` stand-in for process metrics). Process-tree control and system queries checked under Wine.
- [x] First Windows run: startup and idle passed; the first multi-tab page (a `.test` name mapped with `--host-resolver-rules`) never loaded. The cause is unconfirmed because it does not reproduce on Linux. Tabs now use one loopback IP each, with navigation diagnostics on failure. A later Windows smoke test passed.
- [x] Windows smoke test passes. Confirm non-zero `idle_cpu` and `private_bytes` in its results.
- [x] Windows validation passed (reported 2026-12-27): all five benchmark iterations completed, and Module 2.1 is approved. Tab readiness polls a completion flag over DevTools. Tool commit: `2b62616`. The tested browser version and commit were not recorded here.
- [x] Paint and memory reviewed in Windows `schema` 2 results: paint was reported, all tabs painted, and the earlier idle versus five-tab gap is gone (237 and 360 MiB private working set, stock).
- [ ] Record stock and fork baselines, including cold starts after reboot. Needs the fork build from step 2.

## Module 2.2: WebUI code cache (x64)

Chromium 159.0.8154.112. Included in the build candidate.

- [x] Generate caches (`flags.windows.gn`) and enable `WebUIBundledCodeCache` (Windows patch). GN disables generation for the ARM64 cross-build.
- [x] `webui` benchmark scenario, smoke-tested on Linux with stock Helium 0.23.4.1.
- [ ] After approval, build and run the [on/off benchmark](benchmarks/README.md#first-open-of-internal-pages). Check side panels, internal pages and package size.
- [ ] Decide whether to extend caching to Settings. Chromium 159 caches only side panels and shared resources. Settings bundles its own copy of the shared code, so it gets no cache. Extending needs patches to its build, resource packing and URL map.

## Module 3.1: x64 PGO profile validation

- [x] x64 release builds fail without a checksum-verified PGO profile. Another patch version on the same branch is accepted. ARM64 is unchanged. PGO and ThinLTO settings are unchanged.
- [x] Browser commit `0b022bd0`, pinned by Windows commit `ade2ceb`. Unit tests and patch lint passed. The published `159.0.8154.112` profile was readable by the matching Chromium `llvm-profdata`.
- [x] Compiled: `args.gn` sets `pgo_data_path`, the log names the 159.0.8154.112 profile (SHA-256 `6e8b88c1…`), and `base` compiles with `-fprofile-use` and `-flto=thin`.
- [ ] Check how well the profile matches the code. The build suppresses mismatch warnings.
- [ ] Performance validation: compare the build with the Module 2.1 baselines.

## Stock and fork results

Windows 11, i7-1360P, Iris Xe, 16 GB, five iterations, harness `2b62616`, Chromium 159.0.8154.112. Stock ran 2026-12-27, fork 2026-12-30. The fork file records no commit; it is assumed to be the first x64 build.

| Private working set, MiB (median) | Stock | Fork |
| --- | --- | --- |
| Idle | 237 | 242 |
| 5 tabs | 360 | 364 |
| 10 tabs | 495 | 490 |
| 20 tabs | 729 | 729 |
| GPU process, 20 tabs | 162 | 166 |
| Renderers, 20 tabs | 502 | 496 |

- No memory saving. GPU process is about 4 MiB higher in the fork at idle and 20 tabs (cause unknown).
- Warm startup 521 and 547 ms; the ranges overlap.
- The first iteration of both runs loaded 5 and 10 tabs more slowly and used 55 to 90 MiB more (cause unknown).
- The runs were days apart, not interleaved.

## Module 4.1: memory flags

- [x] Six flag names and defaults checked in Chromium 159.0.8154.112 source. Tile and frame reclaim delays are five minutes.
- [x] [Screening test](benchmarks/README.md#memory-flags) rebuilt as a browsing session, with a discarded warm-up, a second baseline and automatic verdicts. Optional `--short` mode screens GPU and renderer groups. Branch `memory-screen-2`.
- [x] [Hosted runner screen](benchmarks/README.md#on-a-github-hosted-runner) automated on free `windows-2025` (no compile). 17 unit tests passed.
- [x] Full ten-tab screen, [run 52831526488](https://github.com/DaniilPersonal/helium-windows/actions/runs/52831526488): Windows `803a9c5`, build run 52668378715 (Windows `6ebc26dc`, browser `d7719c05`).
  - Differences from the laptop: Server 2025 not Windows 11, 4 logical CPUs (EPYC) not 16 (i7-1360P), 1920x1080 not 2560x1440, software D3D11 not Iris Xe.
  - Renderer (usable): baselines differ by 56 MiB (186 and 242 late private working set), so smaller effects are invisible. No flag showed a saving.
  - `heap` used more: renderer private bytes about 230 MiB higher, early and late. De-prioritise.
  - GPU-dependent (indicative): `webgl` lowered GPU process private bytes by about 120 MiB; its private working set was unchanged.
- [ ] Validate `webgl` on the laptop with five runs, and recheck `tiles` there. GPU results cannot be settled on the runner.
- [ ] Decide which flags to adopt as defaults. None are enabled.

## Module 5.1: CPU, startup and background review

- [x] Reviewed Helium's added timers and blocking file reads. Push connects only with subscriptions, the sync poll belongs to the vault backend, and the reviewed Windows updater reads are tiny. No change made.
- [x] Bang catalogue releases unused capacity (browser `4d93112c`). Saving unmeasured, likely under a few MiB.
- [ ] Needs a build and profile before changing: canvas double readback and extra noising buffer (output must stay byte-identical), loading bar animation, uBlock localisation at startup, per-trigger bang string copies.

## Module 7: roadmap reassessment (2026-12-31)

Accept a small, low-risk saving when the code proves it, even below benchmark noise. Behaviour changes and savings that depend on runtime need a test. R1 to R4 and testing T1 to T3 are approved.

Evidence: **code** follows from source (sizes are calculated, not measured); **estimate** is theoretical; **observed** is one run; **benchmark** repeats. Only T2's reserved GPU memory saving and the canvas read speed-up are benchmark-verified.

Inputs: browser `d7719c05`, Chromium 159.0.8154.112. Shortcut (bang) list fetched 2026-12-31: 1.4 MB, 10,708 entries, 13,417 triggers. Simulated 64-bit sizes: list 2.08 MiB, per-profile index 0.96 MiB. Canvas buffers are width x height x 4: 7.9 MiB at 1080p, 31.6 MiB at 4K (8-bit).

Effort: S under a day, M one to three days, L longer.

### Implemented and built

Browser `candidate/memory-2` at `e0c931d1`; compiled and checked (see Build candidate).

| ID | Change | Saving (code) | Checked by |
| --- | --- | --- | --- |
| R1 | Interior `getImageData`: no temporary copy of the readback | One buffer of the read size, briefly | `canvas` check |
| R2 | Same path, 8-bit: read neighbours straight into the noise source | One more buffer, briefly | `canvas` check |
| R3 | Shortcut IDs generated once | 13,417 UUIDs, about 0.6 MiB of short-lived allocations per list load | Shortcuts work |
| R4 | 32-bit `Bang::id`, packed with the category | 8 bytes per entry, 0.10 MiB | Shortcuts work |

The `canvas` check compares 800 partial reads with full reads (8-bit and float16, both canvas modes).

### Test results (2026-12-31)

First build, Windows Server 2025 without a GPU, harness `e4f1e34`. Median change with 95% bootstrap interval; `control` repeats `off`.

| ID | Result | Decision |
| --- | --- | --- |
| T1 startup features | [Together](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977777799), late idle -2.2 MiB [-7.1, +5.4]: the earlier 6 MiB did not repeat. One at a time ([1](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977782534), [2](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977787762), [3](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977793245), [4](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977799825)), no change clearly exceeded `control` | Do not adopt |
| T2 WebGL flags | [GPU private bytes -75 MiB](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977802392) [-100, -64], second run to show it (earlier -120). Working set, tab switch and scroll: no clear change | Optional; laptop check first |
| T3 no spare process | [One fewer renderer](https://github.com/DaniilPersonal/helium-windows/actions/runs/52977773122): renderer memory -5.8 MiB [-8.8, -2.2]; whole tree -3.4 [-10.8, +2.6]. New-site load +32 ms [+24, +36], about 23% slower | Do not adopt |

T2 still needs a real GPU and a visual check: use WebGL pages with `--enable-features=WebGLDiscardBackBuffer,WebGLDeleteBuffersInBackground` on the laptop.

### Deferred

| ID | Change | Saving and evidence | Risk and trade-off |
| --- | --- | --- | --- |
| T4 | Compact shortcut list | About 0.7 MiB, estimate | More custom code |
| T5 | Load shortcut list on first `!` | Up to 3 MiB until used, calculated | First-use delay; host lookups need the list |
| T6 | Buffer three rows while noising | One buffer per full read or export, calculated | Rewrites noise loop |
| T7 | One canvas readback | One GPU round trip per interior read, code | Noise output must match |
| T8 | Stop loading bar pulse | CPU and GPU during load, estimate | Visible change |
| T9 | Delay uBlock localisation | Startup time, estimate | Extension startup |
| T10 | Skip redundant frames | CPU, estimate | Display glitches |
| T11 | Freeze tabs on low memory | Under pressure only, estimate | Tabs stop working |
| T12 | `tiles`, `frames`, `driver` flags | None shown: one noisy run | Blank areas, slow tab return |

### Not recommended

| Item | Evidence |
| --- | --- |
| Disable Cast | Estimate near zero: discovery already waits for use. Loses casting |
| Share duplicate shortcut strings alone | 0.18 MiB, simulated; better covered by T4 |
| Remove WebXR or PDF drawing | Smaller package; idle memory estimate near zero. Loses features |
| Remove crash handler | 1.5 to 3 MiB process, identity unconfirmed. Loses crash reports |
| `heap` flag | Renderer private bytes about 230 MiB higher, observed |
| Preloading, weaker noise, uBlock or security, `-march=native` | Trade privacy, protection or compatibility for speed |

### Already in the first build

| Item | Saving and evidence |
| --- | --- |
| Shortcut list capacity (`4d93112c`) | About 0.25 MiB, calculated |
| Extension storage scan (#3296), task per extension event (#3298) | Less work, code |
| Stack profiler off (#3270) | 265 ms startup, upstream benchmark |
| WebUI code cache | Faster internal pages, estimate; larger package |
| PGO and ThinLTO | Speed, estimate; mismatch warnings suppressed |

### Already in place

Memory Saver, tab freezing, deferred session restore, no background mode, no preloading or ripples, no AI or Hangouts extensions, no mDNS, remoting, reporting or Safe Browsing (patches and GN flags).

## Build candidate

Unsigned x64, built 2026-12-31: Windows `31fff0f`, browser `e0c931d1`, [run](https://github.com/DaniilPersonal/helium-windows/actions/runs/52990063534), one 54-minute job under a 90-minute limit (about $14 estimated from the first build; billing and remaining trial allowance not checked). Compilation and PGO/ThinLTO check passed. [Artifact](https://github.com/DaniilPersonal/helium-windows/actions/runs/52990063534/artifacts/18343850534) expires **2027-01-04**; copy in `~/var/helium-builds/run-52990063534` on the dev host. Not merged or published.

[Comparison with the first build](https://github.com/DaniilPersonal/helium-windows/actions/runs/52999536331) (Windows Server 2025, no GPU, harness in that run's commit). `chrome.dll` differs between the builds.

| Check | Result |
| --- | --- |
| Canvas pixels | 0 mismatches in 800 reads, both builds |
| Shortcuts | `!w !gh !yt !a !hn` passed, both builds |
| 1 px canvas read | 2.45 to 2.19 µs, -10% [-18, -2] |
| 512 px canvas read | 6.27 to 5.25 ms, -16% [-24, -13] |
| Idle and 10-tab memory, page load, input, script | No clear change |
| Startup | Inconclusive: warm starts split near 0.5 s and 2.9 s in every arm |

Canvas times: five runs per build, first build always measured first; an [earlier run](https://github.com/DaniilPersonal/helium-windows/actions/runs/52998212877) showed the same direction. Other metrics: eight alternating iterations with a repeat of the first build as control. R1 and R2's brief memory savings were not measured.

- [x] Build, canvas pixels, shortcuts, hosted comparison.
- [ ] Smoke-test on Windows, complete the Module 2.2 checks, benchmark against stock and check `webgl`.
- [ ] Optional: T2 laptop check.
- [ ] Upstream browser `718ef394` (command refactor, no performance purpose) is not pinned. Take it with the next upstream update.

First x64 build (2026-12-30): Windows `6ebc26dc`, browser `d7719c05`, [run](https://github.com/DaniilPersonal/helium-windows/actions/runs/52668378715), one 68-minute job (about $17.50 at list price; billing not checked). Unsigned, without auto-update. [Artifacts](https://github.com/DaniilPersonal/helium-windows/actions/runs/52668378715/artifacts/18210523031) and symbols expire **2027-01-03**; hosted screens need them. The installers and portable ZIP are also in `~/var/helium-builds/run-52668378715` on the dev host.

### Changes newer than stock

Stock 0.23.4.1 pins browser `e90dedf8`. The candidate has the same Chromium (159.0.8154.112) and revision (4), so record commits with results. A stock comparison measures all of these together, not only the fork's changes. Flag tests use one build and are unaffected.

| Change | Potential effect on comparisons |
| --- | --- |
| Stack sampling profiler off (#3270) | Lower startup and early CPU. Upstream measured 1953 to 1688 ms over the first 40 s on Windows. |
| No extension storage scan on first write (#3296) | Lower startup I/O and browser memory with large extension storage, possibly including uBlock. |
| No task per extension event (#3298) | Lower CPU with active extensions. |
| Bundled WebUI code cache (Windows) | Faster first open of internal pages; larger package. |
| Bang catalogue capacity | Slightly lower memory, unmeasured. |
| Hyphenation dictionaries (#3275) | Layout and memory can differ on `hyphens: auto` pages. |
| Secure DNS kept under unrelated policies (#3278) | Page loads can differ on managed machines. The local benchmark is unaffected. |
| DevTools crash backports (#3286) | Benchmark stability only. |

Also included, with no expected performance effect: popups-to-tabs fix, progress bar, focus ring and audio indicator fixes, password-manager extensions, recovery key format, enterprise device info, translation provider choice, uBlock file order and PGO profile validation.

## Upstream updates

Keep both clones under `~/var/apps`, with `origin` pointing to the writable fork and `upstream` pointing to the corresponding Imputnet repository.

```sh
git -C ~/var/apps/helium remote add upstream https://github.com/imputnet/helium.git
git -C ~/var/apps/helium-windows remote add upstream https://github.com/imputnet/helium-windows.git
```

1. In both clones, run `git fetch --prune upstream` and review `git log --oneline HEAD..upstream/main`. Check the Windows upstream gitlink with `git ls-tree upstream/main helium-chromium`.
2. Review updates on branches from the forks' `origin/main`. Use a fast-forward when possible and a reviewed merge when fork commits have diverged. Publish the compatible browser commit to the Helium fork before referencing it from Windows.
3. On the Windows update branch, keep the fork URL in `.gitmodules`. Run `git submodule sync --recursive` and `git submodule update --init --recursive`. Fetch the submodule's `origin`, check out the chosen commit with `git -C helium-chromium checkout --detach <commit>`, and stage `helium-chromium`. Keep the Windows release's matching source revision when integrating a Windows upstream release.
4. Review the gitlink, run the patch lint command below, and confirm the build trigger is still manual. Record both commit IDs in the update review.

```sh
python3 helium-chromium/devutils/lint.py -t .
```

## Unsigned test builds

- On a Windows x64 development machine, follow the [README setup](README.md#setting-up). After approval, run `python build.py` and `python package.py` from the checkout. The unsigned installers and portable ZIP are written to `build`. Azure credentials are unnecessary.
- For an approved hosted build, manually dispatch **Build Windows binaries on Depot**. The defaults build x86_64 only and upload `helium-x86_64-unsigned` for local testing. Enable **Also build arm64** to include arm64. Pushes and pull requests run patch lint only.

## Depot access

- Connect a Depot organisation to GitHub through the Depot GitHub App. Grant access to `DaniilPersonal/helium-windows` and allow the public fork in the Actions runner group. GitHub App authorisation supplies runner access. [Depot setup](https://depot.dev/docs/github-actions/quickstart)
- Confirm billing and runner capacity, then set the GitHub Actions variable `DEPOT_WINDOWS_RUNNER` to an approved Windows Server 2025 label. Upstream used `depot-windows-2025-64`. Check disk, RAM and cost before selecting a size. [Depot runner types](https://depot.dev/docs/github-actions/runner-types)

## Optional signing and publication

- To sign packages, configure the Azure Artifact Signing account and profile, grant its service principal signing access, and add Actions secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AZURE_SIGNING_ENDPOINT`, `AZURE_SIGNING_ACCOUNT` and `AZURE_SIGNING_CERTIFICATE_NAME`. Then enable **Sign packages with Azure Artifact Signing** when dispatching the workflow.
- For Widevine VMP signing, configure `EVS_ACCOUNT_NAME` and `EVS_PASSWD`. Review the fork's update feed and the `WINSPARKLE_ED_KEY` and `WINSPARKLE_AUTHENTICODE_ORG` settings before publishing.
- Enable **Publish a prerelease (requires signing)** to publish the signed x86_64 packages and the signed arm64 packages if selected.
