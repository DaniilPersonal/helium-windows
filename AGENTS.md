# Repository guidance

- Read [BRIEF.md](BRIEF.md) and [PLAN.md](PLAN.md) before changing this repository.
- This repository owns Windows build and packaging. Shared browser changes belong in `DaniilPersonal/helium`. Pin an exact published fork commit in `helium-chromium`.
- Keep build and release dispatch manual. Obtain approval before compiling, using paid runners or publishing artifacts. Keep credentials in the service's secret store.
- Verify configuration changes with patch lint and static workflow checks. Record the Windows and browser commits when reporting build or benchmark results.
