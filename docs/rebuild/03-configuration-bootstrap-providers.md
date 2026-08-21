# 03. 設定、Bootstrap、Provider

## Config

`Config` は `data: dict` と optional `path` を持ちます。path 指定がなければ `VIGIL_CONFIG` を読みます。存在する YAML は defaults に deep merge し、nested mapping は再帰 merge、scalar/list は user value で置換します。存在しない file は default Config、save は `yaml.safe_dump(sort_keys=False)` です。

```yaml
version: "1.0"
demesne_root: ~/.local/share/vigil
metronome: {interval_min_seconds: 2.0, interval_max_seconds: 60.0, arousal_default: 0.5}
providers:
  default_provider: openai
  default_model: gpt-4o
  purposes: {cortex: openai:gpt-4o, undercurrent: ollama:llama3.2:1b, savants: anthropic:claude-3-5-sonnet-20241022, letters: openai:gpt-4o}
governance: {allow_auto_model_switching: false, allow_auto_tuning: false}
permission_mode: policy
tools: {enabled: [shell, edit, read, remember, spawn_deed, spawn_savant, speak, draft_letter, schedule, git, kill]}
permission_overrides:
  sandbox: {network_deny: true, allow_destructive: false, allow_chaining: false, allow_workspace_escape: false, timeout_seconds: 30.0}
threshold: {quiet_hours: {start: "22:00", end: "08:00"}, max_daily_letters: 20, social_debt_limit: 3}
media: {policy: metadata_only}
gateway: {queues: auto, webhook_port: 8765, ack: {enabled: {telegram: true, discord: true, whatsapp: true, wechat: true, web: true, cui: true, cli: true}, model_override: null}}
core: {tick_quota_seconds: 30.0, obsession_timeout_seconds: 600, parse_retries_cortex: 10, thinking_level: medium, max_acts_per_thought: 0}
```

| validation | 有効条件 |
|---|---|
| metronome | mapping、min/max は非負、`max >= min` |
| threshold | mapping、quota/debt 非負、quiet hour は `HH:MM` |
| core | mapping、quota/timeout 正、retries 非負、thinking は low/medium/high、`max_acts_per_thought` は非負（0 = 無制限） |
| permission mode | policy/auto/god のみ |
| tools | list または単一 string、unknown act は拒否 |
| governance | auto switching/tuning は常に false。true は `ConfigRefusedError` |

`as_safe_yaml()` は key 名が `api_key/token/secret/password/aes_key` を含む値を再帰的に `[REDACTED]` にします。`tools.enabled=None` は全 tool 有効です。

## SecretStore と ProviderRegistry

secret は config に書かず OS keyring を優先する `SecretStore` に保存します。API は `set/get/delete/status` です。Web は value ではなく存在状態だけを返します。provider key は `<provider>:api_key`、Telegram は `VIGIL_TELEGRAM_TOKEN` を優先して `telegram:api_key` を fallback にします。取得した secret は Redactor に登録します。

purpose は `cortex`、`undercurrent`、`savants`、`letters` です。`hearth/providers.json` は `{"purposes":{"cortex":"openai:gpt-4o"}}` 形式で、Config defaults より優先します。save は temp file から replace です。

| provider | base URL | contract |
|---|---|---|
| openai | `https://api.openai.com/v1` | chat completions / Bearer |
| anthropic | `https://api.anthropic.com/v1` | messages / x-api-key |
| mistral | `https://api.mistral.ai/v1` | OpenAI-style chat |
| ollama | `http://localhost:11434` | `/api/chat` |
| nim | localhost `:8000/v1` または `VIGIL_NIM_BASE_URL` | OpenAI-compatible |
| openrouter | `https://openrouter.ai/api/v1` | OpenAI-style chat |

実行可能 provider は openai/anthropic/mistral/nim/openrouter/ollama です。`nvidia-nim` は nim に normalize します。completion timeout は 30 秒。429/500/502/503/504、transport/network/timeout は最大 10 回、base 1 秒指数 backoff + jitter で retry します。`Retry-After` 整数秒を優先し、連続 timeout は 2 回で中断、429 以外の 4xx は fail-fast です。

`bind(purpose, provider, model, consent_channel)` が許す channel は cli/config_edit/cui/web/bootstrap です。auto binding はありません。`suggest_model_change` は pending proposal を保存するだけで、`apply_proposal` が consent channel を確認してから binding と audit を更新します。

## Bootstrap

`vigil env` は probe → plan → consented action → verify の流れです。probe は OS、distro、init、pkg manager、Python、Git、SQLite、Redis、port、disk、keyring、network、Ollama、NIM、process、locale、terminal を読むだけです。Step は ID/title/risk/action/optional rollback/done predicate を持ちます。risk は LOW/MEDIUM/HIGH/CRITICAL。`--yes` は LOW/MEDIUM の user-scoped step だけを自動承認し、keyring と service は常に consent 必須です。result は `hearth/setup_report.json` に記録し、失敗時は適用済み rollback を逆順 best-effort 実行します。
