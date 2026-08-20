# VIGIL

> **VIGIL** is a persistent, autonomous cognitive architecture that operates from its **Demesne**: a user-controlled filesystem and process territory that it treats as its body and home.

VIGIL is built for long-running, inspectable operation rather than one-shot conversations. Its core loop runs independently of user input; it maintains continuous internal state, persists context across restarts, and routes messages from multiple interfaces through a common event model. The project never changes, tunes, retrains, or switches its own models without explicit human consent.

## Highlights

| Area | What VIGIL provides |
|---|---|
| **One-command operation** | `vigil` safely bootstraps a first-run environment and opens the terminal interface. |
| **Persistent state** | Context, vitals, conversation history, and append-only records survive restarts. |
| **Human control** | High- and critical-risk actions require explicit, auditable approval through a named channel. |
| **Multiple surfaces** | A terminal CUI, local web interface, headless loop, and messaging gateway share a normalized event model. |
| **Provider governance** | Provider setup is explicit; model changes always require human consent. |

## Quick start

VIGIL requires **Python 3.11 or later**. Installing the package in editable mode is the recommended path when running directly from a clone.

```sh
git clone https://github.com/AInohogosya/VIGIL.git
cd VIGIL
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
vigil
```

On first run, VIGIL creates the safe, user-scoped parts of its Demesne and then opens the terminal interface. Use `/help` inside the interface for interactive commands. Run `vigil setup` when you are ready to configure a provider and model, and run `vigil doctor` for environment diagnostics.

## Common commands

| Command | Purpose |
|---|---|
| `vigil` or `vigil up` | Bootstrap when needed, then start the terminal interface. |
| `vigil setup` | Start the provider and model onboarding flow. |
| `vigil doctor` | Check the environment and receive actionable repair hints. |
| `vigil run --dry` | Exercise the core loop without performing live work. |
| `vigil status` | Show a concise Demesne summary. |
| `vigil telegram` | Run the loop behind a Telegram long-polling gateway. |
| `vigil env` | Access fine-grained bootstrap controls. |

## Documentation

Start with the **[documentation index](docs/README.md)**. The following pages address the most common operator and contributor needs.

| Topic | Description |
|---|---|
| [Quick start](docs/quickstart.md) | Installation, first run, and troubleshooting. |
| [Terminal interface](docs/cui.md) | The CUI, slash commands, and approvals. |
| [Web interface](docs/web.md) | Local web surface and runtime behavior. |
| [CLI reference](docs/cli.md) | Commands, flags, and exit behavior. |
| [Configuration](docs/configuration.md) | `config.yaml` reference and configuration guidance. |
| [Architecture](docs/architecture.md) | Component map and persistent-state model. |
| [Development guide](docs/development.md) | Local setup, quality checks, and pull-request workflow. |
| [Release process](docs/release.md) | Maintainer checklist for a public release. |
| [Design decisions](DECISIONS.md) | The reasoning behind ;s durable design choices. |VIGIL

## Project layout

```text
src/vigil/        Application package
  bootstrap/       First-run plan, probes, and verification
  core/            Metronome, cortex, bazaar, and vitals
  gateway/         Message ingress, routing, identity, and channel adapters
  providers/       Provider registration and credential handling
  web/             Local web runtime and static assets
tests/             Automated test suite
docs/              Operator, developer, and release documentation
examples/          Annotated configuration examples
deploy/            launchd and systemd service examples
```

## Development

Install the development dependencies and run the ;s standard checks before opening a pull request.project

```sh
pip install -e ".[tests]"
pytest
ruff check src tests
mypy src/vigil
```

Please read the [contribution guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md), and [security policy](SECURITY.md) before participating. For product direction, consult the [roadmap](ROADMAP.md); it describes intentions rather than commitments.

## Security and privacy

VIGIL may handle provider credentials and private conversation data within its local Demesne. Do not commit secrets, real configuration files, or user data. Use the private reporting path in [SECURITY.md](SECURITY.md) for suspected vulnerabilities, and see [the privacy and data guide](docs/privacy-and-data.md) for VIGIL may local-operation guidance.

## License

VIGIL is distributed under the [MIT License](LICENSE). The repository may contain components with their own license files; retain all applicable notices when redistributing those components.

## Support

Use [GitHub Discussions](https://github.com/AInohogosya/VIGIL/discussions) for questions and ideas, and [GitHub Issues](https://github.com/AInohogosya/VIGIL/issues) for reproducible defects or focused feature requests. The [support guide](SUPPORT.md) explains which channel to use.

