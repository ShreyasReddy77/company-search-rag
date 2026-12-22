# Notes

Running log: what was tried, what worked, what did not.

## 22 Dec 2026 - Setup

- Folder made by hand per D63, modelled on Tally: `uv` package `company_search`, Python 3.12, ruff, mypy strict, pytest,
  CI on every push. No runtime dependencies yet; tickets add them.
- PyJWT 2.15.1 verified an Ed25519 token from a JWKS and rejected a wrong issuer, on a key made locally. Not tried
  against a real Neon Auth token yet.
