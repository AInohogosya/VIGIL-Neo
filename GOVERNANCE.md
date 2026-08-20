# Governance

VIGIL is maintained as an open-source project with a preference for transparent, evidence-based decisions.

| Role | Responsibilities |
|---|---|
| **Users** | Report defects responsibly, ask questions constructively, and protect private data when sharing diagnostics. |
| **Contributors** | Propose focused changes, follow project policies, supply validation, and engage respectfully. |
| **Maintainers** | Review contributions, protect project invariants, manage releases, and enforce community and security policies. |
| **Repository owner** | Holds final responsibility for repository settings, release authority, and stewardship decisions. |

## Decision-making

Day-to-day maintenance decisions are made through issues, discussions, pull-request reviews, and commit history. Significant changes should begin with a public discussion whenever practical. Significant changes include those that alter the persistent-state model, approval boundaries, model-governance guarantees, supported interfaces, public configurationDay-to-day maintenance decisions are made through issues, discussions, pull-request reviews, and cts, alternatives, testing evidence, and documented trade-offs. When consensus is not reached, the repository owner makes the final decision. Architectural decisions should be captured in [DECISIONS.md](DECISIONS.md).

## Project invariants

VIGIL must not automatically change, tune, retrain, or switch models without explicit human consent. Persistent state must remain inspectable and recoverable. High- and critical-risk actions must preserve explicit, auditable approval boundaries. Credentials and private data must not be committed or casually exposed.

## Release authority

Maintainers may request revisions, tests, documentation, or a narrower scope before merging. The repository owner controls protected branches, release tags, package publication, security advisories, and automation settings. See the [release guide](docs/release.md) for the standard publication checks.
