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

Replaces the 10 MiB minimum: adopt a saving of 2 MiB or more that is repeatable, low-risk and maintainable. Repeatable means two interleaved runs agree and each 95% interval excludes zero. Awaiting approval; nothing below is implemented.

The harness still applies 10 MiB (`FLOOR` in `benchmarks/flags.py`). Iterations needed per arm for 2 MiB (estimate: 80% power, spread from 14 samples in [run 52865749514](https://github.com/DaniilPersonal/helium-windows/actions/runs/52865749514)):

| Idle metric | Iterations |
| --- | --- |
| Browser process private working set | under 5 |
| GPU process | 26 |
| Renderers | 46 |
| Whole tree, late | 72 |

Ten-tab screens cannot resolve 2 MiB: two baselines differed by 57 MiB ([run 52831526488](https://github.com/DaniilPersonal/helium-windows/actions/runs/52831526488)).

Effort: S under a day, M one to three days, L longer. Benefits marked "est." are unmeasured.

### Enablers (no product change)

| ID | Status and evidence | Benefit | Effort | Risk and trade-off | Action |
| --- | --- | --- | --- | --- | --- |
| E1 Keep the test build | Expires 2027-01-03 (artifact API). Local copy on dev host | Hosted tests stay possible | S | Re-uploading publishes an unsigned build | Approve first |
| E2 Measure 2 MiB | Not built. `FLOOR` is 10; table above | Makes every item below decidable | M | Hours of free runner time per comparison | Approve: parallel interleaved jobs, paired differences |
| E3 Stock against fork | Days apart: fork +5 MiB idle, +4 MiB GPU (Stock and fork results) | Finds or clears a regression | S | None | Approve |

### Low implementation risk (default or flag change, reversible)

| ID | Status and evidence | Benefit | Effort | Risk and trade-off | Action |
| --- | --- | --- | --- | --- | --- |
| L1 Startup features | Reopened. Late idle 190 MiB on, 196 off and control; one run (52865749514) | Up to 6 MiB; no clear startup gain | M | Off by default upstream; lazy services may expose ordering bugs | Test singly, adopt repeaters |
| L2 `webgl` flags | Shortlisted. GPU private bytes 322 MiB against 443 and 449; working set unchanged; software GPU (52831526488) | Lower GPU commit | S | WebGL smoothness and correctness unchecked | Validate on laptop |
| L3 `tiles` | Inconclusive. 458 MiB against 382 and 439, one run (52831526488) | Unknown | S | Blank areas when scrolling | Validate on laptop |
| L4 `frames`, `driver` | Inconclusive. 476 and 409 MiB against 382 and 439, one run | Unknown | S | Slower tab return | Laptop, after L2 and L3 |
| L5 Bang trigger strings | Deferred. Name and URL copied per trigger (source audit, `1e76334f`) | Unknown, may reach 2 MiB | S | Code change needs a build | Size the catalogue first |
| L6 CPU features | `ThrottleRepeatedNoDamageFrames`, `SkipRedundantSendFrameChanged` off by default (159 source) | CPU, est. small | M | Frame or window glitches; harness barely measures this | Defer |

### Medium implementation risk (behaviour or speed trade-off)

| ID | Status and evidence | Benefit | Effort | Risk and trade-off | Action |
| --- | --- | --- | --- | --- | --- |
| M1 No spare renderer | New. `SpareRendererForSitePerProcess` on (159 source); three renderers at idle, one presumed spare | Est. over 2 MiB | S | Slower new-site navigation | Test memory and load time |
| M2 Disable Cast | Reopened. `MediaRouter` on, discovery already delayed (159 source) | Unknown | S | Loses casting | Test; decide on result |
| M3 Loading bar pulse | Deferred. Repeats with blur while loading (`location_bar_progress_view.cc`) | CPU and GPU during load | S | Visible change; needs a build | Trace first |
| M4 Freeze tabs on memory pressure | `InfiniteTabsFreezingOnMemoryPressure` off (159 source) | Under pressure only | M | Background tabs stop working; no pressure test exists | Defer |
| M5 uBlock localisation | Deferred. Synchronous at startup (`ublock-install-as-component.patch`) | Startup time, unknown | M | Extension startup order | Trace first |

### High implementation risk (rendering, security or lost function)

| ID | Status and evidence | Benefit | Effort | Risk and trade-off | Action |
| --- | --- | --- | --- | --- | --- |
| H1 Canvas single readback | Deferred. Second `readPixels` for interior rects (`canvas_noising_helper.cc`) | Faster small `getImageData` | L | Noise output must stay identical | Defer until pixel tests exist |
| H2 Canvas temporary buffers | Deferred. `QuantizePixels` copies the pixels (same file) | About 32 MiB briefly for a 4K RGBA8 canvas | L | As H1 | Defer with H1 |
| H3 Remove WebXR | Present: OpenXR on for Windows (159 source) | Package size; RAM est. near zero | M | Loses VR sites | Keep |
| H4 Remove PDF drawing | Present: `enable_pdf_ink2` not overridden | Package size; RAM est. near zero | M | Loses annotation | Keep |
| H5 Remove crash handler | Unlisted processes use 1.5 to 3 MiB (52865749514); identity unconfirmed | Est. up to 3 MiB | M | Loses crash reports | Keep |

### Implemented, unvalidated

| ID | Status and evidence | Benefit | Effort | Risk and trade-off | Action |
| --- | --- | --- | --- | --- | --- |
| V1 WebUI code cache | In first build (`c604726`) | Faster internal pages | S | Package size; memory effect unmeasured | Run `webui` and idle on/off |
| V2 PGO and ThinLTO | Compiled (Module 3.1) | Speed | S | Mismatch warnings suppressed | Benchmark with E3 |
| V3 Bang catalogue capacity | In first build (`4d93112c`) | Est. under a few MiB | S | None known | Keep |
| V4 Upstream profiler and extension fixes | In first build (Build candidate) | Startup, extension CPU | S | None known | Keep |
| V5 Settings code cache | Not cached (Module 2.2) | Faster Settings | L | Build patches, more memory or size | Defer until V1 |

### Already in place: no action

| Item | Evidence |
| --- | --- |
| Memory Saver, tab freezing | `memory-saving-by-default.patch`, `infinite-tab-freezing.patch` |
| Deferred session restore | `lazy-session-restore.patch` |
| No background mode after closing | `modify-default-prefs.patch` sets it off |
| AI features and component extensions | `disable-ai.patch`, `remove-unused-ai-resources.patch` |
| Hangouts extension | Built only with Google internal sources (159 `features.gni`) |
| mDNS, service discovery, remoting, reporting, Safe Browsing | `flags.gn`; discovery follows mDNS |
| Preloading, ripples | `disable-page-preloading.patch`, `disable-ink-ripple-effect.patch` |
| Idle utility processes | Only network and storage (52865749514) |
| Push and sync idle work | Module 5.1 source review |

### Rejected

| Item | Potential benefit | Effort | Evidence and trade-off | Action |
| --- | --- | --- | --- | --- |
| `heap` flag | None seen | S | Renderer private bytes about 230 MiB higher (52831526488) | Stay rejected |
| Preloading | Faster navigation, more memory | S | Undoes a privacy patch | Stay rejected |
| Weaker noise, uBlock or security | Some speed or memory | M | Loses protection | Stay rejected |
| `-march=native` | Speed, unmeasured | S | Breaks other hardware | Stay rejected |

## Build candidate

Next: Windows branch `candidate/memory-2`, browser `d7719c05` (unchanged). It adds only CI and test changes, so its binaries should match the first x64 build. **Do not build it.** Build again once a browser or packaging change is adopted.

- [x] CI runs patch lint and the benchmark tests ([run](https://github.com/DaniilPersonal/helium-windows/actions/runs/52865816024)).
- [ ] Smoke-test the first x64 build on Windows, complete the Module 2.2 checks, benchmark against stock and validate `webgl` and `tiles`.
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
