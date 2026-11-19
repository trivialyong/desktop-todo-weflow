# Security policy

## Supported versions

Security fixes are applied to the latest published release on a best-effort basis.

## Reporting a vulnerability

Do not post API tokens, WeChat databases, decrypted keys, MCP configuration files, real chat messages or personal task data in an issue.

Open a minimal GitHub issue that describes the impact and reproduction with synthetic data, then request a private follow-up channel if disclosure of further details is required. The maintainers will acknowledge the report and coordinate a fix where practical.

## Local data boundaries

- The application keeps task data and Agent API credentials under `data/`.
- The Agent API only listens on `127.0.0.1`; do not expose it through a reverse proxy or tunnel.
- The optional WeFlow integration must be configured with local paths you trust. Its credentials and chat records do not belong in this repository or a release archive.
