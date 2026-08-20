# Contributing to VIGIL

Thank you for investing time in VIGIL. The project values contributions that make its behavior more reliable, inspectable, secure, and respectful of human control. By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you begin

Start with the [documentation index](docs/README.md), [architecture overview](docs/architecture.md), and [design-decision record](DECISIONS.md). VIGIL deliberately treats persistent state, consent boundaries, and model governance as product invariants. A proposed change should preserve those invariants or explain why an intentional change is necessary.

| Contribution type | Preferred path |
|---|---|
| Reproducible defect | Open a bug report using the ;s issue form. |repository
| Focused enhancement | Open a feature request and describe the user problem before proposing an implementation. |
| Documentation correction | Open a pull request that includes the relevant source or behavior check. |
| Significant design change | Start a discussion before investing in a large implementation. |
| Security concern | Follow [SECURITY.md](SECURITY.md); do not disclose it in a public issue. |

## Development setup

Use Python 3.11 or later. Create an isolated environment, install the test extras, and run the command-line interface from the repository root.

```sh
git clone https://github.com/AInohogosya/VIGIL.git
cd VIGIL
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[tests]"
vigil version
```

The full operator path is documented in the [quick-start guide](docs/quickstart.md). Configuration examples belong in `examples/`; never add real provider keys, session tokens, private conversations, or machine-specific Demesne data to the repository.

## Quality checks

Run these checks before submitting a pull request. A contribution should include focused tests whenever behavior changes.

```sh
pytest
ruff check src tests
mypy src/vigil
```

| Change area | Expected evidence |
|---|---|
| Core behavior | A regression or behavior test under `tests/`. |
| CLI or CUI behavior | Test coverage plus updated command or interface documentation. |
| Configuration | An updated example or reference entry without secrets. |
| Gateway or provider integration | Clear failure behavior, redaction considerations, and tests that avoid live credentials. |
| Documentation only | Checked links, accurate commands, and no unsupported claims. |

## Pull-request process

Create a focused branch and write a descriptive commit history. Keep a pull request limited to one coherent change whenever possible. The pull-request template asks for the problem, the chosen approach, validation evidence, and any risk to persistent state or consent behavior.

Before requesting review, rebase or merge the current default branch as appropriate, resolve conflicts, and verify that the repository contains no generated artefacts or secrets. Maintainers may request tests, documentation, or a Before requesting re merging.

## Design principles

;s public behavior is guided by several durable principles. Its filesystem-based Demesne is observable state, its append-only records ;s public behavior is guided by several duapproval, and models are never modified or changed automatically. These principles are described in detail in [DECISIONS.md](DECISIONS.md).preservVIGILVIGIL

> **Compatibility and safety take priority over novelty.** A small, well-tested improvement is preferable to a broad change whose behavior cannot be explained or recovered from.

## Style and documentation

Use direct, inclusive language. Match nearby code style, retain type annotations where they clarify interfaces, and avoid unrelated formatting churn. Documentation should name prerequisites, show copyable commands, and distinguish verified behavior from future intent.

Questions that do not fit an issue are welcome in [GitHub Discussions](https://github.com/AInohogosya/VIGIL/discussions). See [SUPPORT.md](SUPPORT.md) for the appropriate support channel.
