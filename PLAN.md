# Project plan

1. Establish the two fork checkouts, pinned Windows source and manual build workflow.
2. Connect Depot and configure signing. Run a Windows baseline build after approval and record its commits, hardware, workloads and measurements.
3. Measure targeted changes against the baseline. Verify existing functionality before considering customisation.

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

## Depot and signing

- Connect a Depot organisation to GitHub through the Depot GitHub App. Grant access to `DaniilPersonal/helium-windows` and allow the public fork in the Actions runner group. GitHub App authorisation supplies runner access. [Depot setup](https://depot.dev/docs/github-actions/quickstart)
- Confirm billing and runner capacity, then set the GitHub Actions variable `DEPOT_WINDOWS_RUNNER` to an approved Windows Server 2025 label. Upstream used `depot-windows-2025-64`. Check disk, RAM and cost before selecting a size. [Depot runner types](https://depot.dev/docs/github-actions/runner-types)
- Configure the Azure Artifact Signing account and profile, grant its service principal signing access, and add Actions secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AZURE_SIGNING_ENDPOINT`, `AZURE_SIGNING_ACCOUNT` and `AZURE_SIGNING_CERTIFICATE_NAME`. The current packaging path signs even when GitHub release publication is off.
- For Widevine VMP signing, configure `EVS_ACCOUNT_NAME` and `EVS_PASSWD`. Review the fork's update feed and the `WINSPARKLE_ED_KEY` and `WINSPARKLE_AUTHENTICODE_ORG` settings before publishing.
- After approval, manually dispatch **Build Windows binaries on Depot**. It builds x86_64 and arm64. Leave **Create a release after build is done** off for baseline testing. Pushes and pull requests run patch lint only.
