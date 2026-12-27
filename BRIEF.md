# Project brief

Maintain a Windows-only Helium fork. First, reduce RAM use and improve speed while preserving existing browser functionality. Defer customisation until after baseline measurement and initial performance work.

- [Browser source](https://github.com/DaniilPersonal/helium) holds the shared Helium patches and resources.
- [Windows build and packaging](https://github.com/DaniilPersonal/helium-windows) pins the browser source in `helium-chromium`.
- Compare baseline and candidate builds on the same Windows hardware, with matching profiles and workloads. Track idle and multi-tab memory, cold startup, and browser responsiveness. Smoke-test browsing, extensions, media and Windows install/update behaviour.

Module 1.1 covers Git, documentation and CI configuration. Compilation and paid build runs require separate authorisation.
