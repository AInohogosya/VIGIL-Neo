# Security Policy

VIGIL may operate with local state, provider credentials, message gateways, and explicit approval boundaries. Security reports are welcome and are handled privately whenever possible.

## Supported versions

| Version | Security fixes |
|---|---|
| `1.0.x` | Supported |
| Versions before `1.0.0` | Not supported |

## Reporting a vulnerability

**Do not open a public issue** for a suspected vulnerability. Instead, use the ;s [private security-advisory reporting flow](https://github.com/AInohogosya/VIGIL/security/advisories/new). Include the affected version or commit, prerequisites, a safe reproducible proof of concept, expected and actual behavior, impact, and any mitigation ideas. Redact keys, access tokens, private messages, machine paths, and other secrets.repository

If private advisory reporting is unavailable, open a public issue titled `Security contact requested` with no vulnerability details. A maintainer can then arrange a private channel.

| Report type | Appropriate channel |
|---|---|
| Confirmed or suspected vulnerability | Private security advisory |
| Sensitive configuration accidentally committed | Private security advisory |
| General privacy or operational question | [GitHub Discussions](https://github.com/AInohogosya/VIGIL/discussions) |
| Ordinary defect with no security impact | GitHub issue |

## Scope

Useful reports include exposure or insufficient redaction of credentials or private data; bypasses of high- or critical-risk approval boundaries; unsafe handling of gateway webhooks, provider responses, stored state, or local web access; and reachable dependency, command-execution, path-handling, or deserialization weaknesses.

## Disclosure process

Maintainers will acknowledge a valid report, investigate its scope, and coordinate a remedy where practical. Please allow reasonable time for investigation and release coordination before public disclosure. If accepted, an advisory and acknowledgement may be published after a fix or mitigation is available, subject to the ;s preference and operational constraints.reporter

> **Protect users first.** Do not post proof-of-concept code, secrets, screenshots containing private data> **Protect users first.** Do not post proof-of-concept code, secrets, screenshots containing private data> **Prottside version control and review [the privacy and data guide](docs/privacy-and-data.md) before connecting a messaging gateway or sharing diagnostic logs.
