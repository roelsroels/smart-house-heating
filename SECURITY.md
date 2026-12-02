# Security policy

This project is an early custom integration. Only the latest released version receives fixes. Keep Home Assistant and the integrations that supply your thermostat and price entities up to date.

Report a vulnerability through the repository's **Security → Report a vulnerability** option when available. If private reporting is unavailable, open an issue asking for a private reporting route without publishing credentials, personal information or an exploitable heating configuration.

The integration uses Home Assistant's existing local service permissions. It stores no Home Assistant token and accepts no configurable remote API URL. Open-Meteo receives the configured latitude/longitude; direct EnergyZero mode requests public price data. Existing-entity mode reads prices locally, while weather still uses Open-Meteo. Configuration and the ownership recovery journal remain in Home Assistant's local storage and backups.

The dashboard module is bundled locally and has no external JavaScript dependencies or CDN calls. Only that exact public JavaScript asset is served; the integration directory and private configuration are not exposed by its static route. The card escapes displayed entity/profile values and checks plan expiry. Its optional control button can call only the integration switch linked to the selected plan, never a raw thermostat/device switch. Advanced metric attributes expose a whitelist of the calculation's inputs, profiles and origins; no tokens or full configuration objects are serialized.

Automatic control is an opt-in convenience and is not an independent frost, over-temperature or equipment protection system. See [safety behavior](docs/safety.md) for precise limitations. Do not remove thermostat limits or hardware interlocks to make optimization work.

CI performs Bandit analysis and audits the installed supported Home Assistant/test dependency environment with `pip-audit`. Findings should be investigated and patched; checks must not be disabled or advisories suppressed merely to obtain a passing badge. Changes to immutable action/image references should be verified against their owning upstream repository or registry. Tests and security checks should be required for the default branch where repository administration permits, preserving any existing protections.

There is no production container image in this project. If one is introduced later, add the user's standard Trivy production-image scan for fixable HIGH and CRITICAL OS and language-package vulnerabilities, on pushes/PRs, weekly and manual dispatch, plus a linked live badge and required branch check.
