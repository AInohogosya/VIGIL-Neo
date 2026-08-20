# Examples

Annotated example configuration files. Copy what you need — VIGIL generates
these files on first run; the annotations here explain each field.

## `config.yaml`

```yaml
version: "1.0"

demesne_root: /Users/you/.local/share/vigil

metronome:
  interval_min_seconds: 2.0
  interval_max_seconds: 60.0
  arousal_default: 0.5

providers:
  default_provider: openai
  default_model: gpt-4o
  purposes:
    cortex: openai:gpt-4o            # the chat brain
    undercurrent: ollama:llama3.2:1b # background urges, usually local
    savants: anthropic:claude-3-5-sonnet-20241022
    letters: openai:gpt-4o
  nim:
    base_url: http://localhost:8000/v1   # or VIGIL_NIM_BASE_URL

governance:
  allow_auto_model_switching: false  # MUST stay false — enforced at load
  allow_auto_tuning: false           # MUST stay false — enforced at load

threshold:
  quiet_hours: { start: "22:00", end: "08:00" }
  max_daily_letters: 6
  social_debt_limit: 3

media:
  policy: metadata_only

gateway:
  queues: auto
  webhook_port: 8765
  ack:
    enabled: { telegram: true, discord: true, whatsapp: true, wechat: true, cui: true, cli: true }
    model_override: null

core:
  tick_quota_seconds: 30.0
  obsession_timeout_seconds: 600
```

## `providers.json`

Live bindings (generated and updated by `vigil setup` or the CUI pickers —
always through a consent channel):

```json
{
  "purposes": {
    "cortex": "openai:gpt-4o",
    "undercurrent": "ollama:llama3.2:1b",
    "savants": "anthropic:claude-3-5-sonnet-20241022",
    "letters": "openai:gpt-4o"
  }
}
```

API keys are **never** in this file — they live in the OS keyring or the
encrypted vault.

## First-run output

On first start, `vigil` applies the safe setup steps automatically and
scaffolds the Demesne. The setup report lands at
`hearth/setup_report.json`; an environment survey at `hearth/env_report.json`.
