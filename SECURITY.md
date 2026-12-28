# Security policy

This project is an early custom integration. Only the latest released version receives fixes. Keep Home Assistant and the integrations that supply your thermostat and price entities up to date.

Report a vulnerability through the repository's **Security → Report a vulnerability** option when available. If private reporting is unavailable, open an issue asking for a private reporting route without publishing credentials, personal information or an exploitable heating configuration.

The integration uses Home Assistant's existing local service permissions. It stores no Home Assistant token and accepts no configurable remote API URL. Open-Meteo receives the configured latitude/longitude; direct EnergyZero mode requests public price data. Existing-entity mode reads prices locally, while weather still uses Open-Meteo. Configuration and the ownership recovery journal remain in Home Assistant's local storage and backups.

The dashboard module is bundled locally and has no external JavaScript dependencies or CDN calls. Only that exact public JavaScript asset is served; the integration directory and private configuration are not exposed by its static route. The card escapes displayed entity/profile values and checks plan expiry. Its optional control button can call only the integration switch linked to the selected plan, never a raw thermostat/device switch. Advanced metric attributes expose a whitelist of the calculation's inputs, profiles and origins; no tokens or full configuration objects are serialized.

Automatic control is an opt-in convenience and is not an independent frost, over-temperature or equipment protection system. See [safety behavior](docs/safety.md) for precise limitations. Do not remove thermostat limits or hardware interlocks to make optimization work.

CI performs Bandit analysis and audits the installed supported Home Assistant/test dependency environment with `pip-audit`. Findings should be investigated and patched; checks must not be disabled or advisories suppressed merely to obtain a passing badge. Changes to immutable action/image references should be verified against their owning upstream repository or registry. Tests and security checks should be required for the default branch where repository administration permits, preserving any existing protections.

There is no production container image in this project. If one is introduced later, add the user's standard Trivy production-image scan for fixable HIGH and CRITICAL OS and language-package vulnerabilities, on pushes/PRs, weekly and manual dispatch, plus a linked live badge and required branch check.

## Test runtime Pillow

Home Assistant 2026.11.3 pins Pillow 13.0.0, which is affected by [CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9). After installing Home Assistant, both CI jobs replace that pin with the checksum-verified source from [Pillow's upstream fix](https://github.com/python-pillow/Pillow/pull/10641). A regression check exercises the patched ImageMath operations. This override only applies to isolated development and CI environments. Home Assistant's package metadata still requests 13.0.0.

The PyPI audit skips unpublished versions. A second, strict OSV audit checks the installed environment including the Pillow source build. Once the supported Home Assistant test release pins a fixed version, remove the override and its build-specific version check. Installing this integration does not update Pillow in Home Assistant.

## Test runtime JSON backend

The pinned HA test release declares `orjson==3.13.0`, which has unpatched vulnerabilities. Following [Trail of Bits’ transitive-dependency migration guidance](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/), the isolated development/CI environment installs pinned `meteorjson[orjson]` and `meteorjson-orjson`, then removes the original `orjson` distribution and code. Its startup import hook supplies the same API through the patched backend. This is a replacement, not an audit ignore: `pip-audit --local` still scans every installed distribution and fails on findings.

Both test and security workflows run `scripts/verify_json_backend.py` in a fresh Python process before testing/auditing. It rejects a remaining legacy distribution or orphaned original module, verifies that HA's JSON helper and `orjson` imports use `meteorjson`, and exercises HA serialization/deserialization. The full integration suite then runs with that same backend.

HA's dependency metadata still names the original package, so a plain `pip check` reports the intentionally excluded legacy requirement. The import verification and full suite validate the explicit compatibility replacement instead of pretending that metadata declaration changed. Installing more HA dependencies can restore the old distribution; rerun the documented removal and verification after development installs.

This setup changes only development/CI, not HACS installation requirements or the user's HA core packages. Keep HA core updated using its supported update mechanism; installing this integration does not patch its host. The temporary fork's announced security-maintenance window ends on 31 May 2027; review this replacement before then and migrate when upstream provides a supported permanent solution.
