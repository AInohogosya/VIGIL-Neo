# 設定

既定の Demesne は `~/.local/share/vigil` です。CLI は通常 `<demesne>/hearth/config.yaml` を読むか作成します。設定クラス自体は `VIGIL_CONFIG` も参照できますが、CLI の通常経路では explicit Demesne の config を優先します。

## 既定値

| key | 既定値 | 備考 |
|---|---:|---|
| `version` | `1.0` | 設定 schema の文字列 |
| `demesne_root` | `~/.local/share/vigil` | 状態保存先 |
| `metronome.interval_min_seconds` | `2.0` | 最小 tick 間隔 |
| `metronome.interval_max_seconds` | `60.0` | 最大 tick 間隔。interactive runtime では最大 5 秒に絞る |
| `metronome.arousal_default` | `0.5` | 初期 arousal |
| `providers.default_provider` | `openai` | default provider 名 |
| `providers.default_model` | `gpt-4o` | default model 名 |
| `providers.purposes` | cortex / undercurrent / savants / letters の binding | provider と model の初期組み合わせ |
| `permission_mode` | `policy` | 許可判定 mode |
| `autonomy.action_policy` | `read`、`remember`、`sleep`、`speak` は `auto`。その他は `approval` | 通常チャネルへの返信（`speak`）のみ、非対話時も承認不要。`draft_letter` を含むその他の操作は既定で承認が必要 |
| `tools.enabled` | 全 act type | `shell`、`git`、`kill`、`read`、`edit`、`speak`、`draft_letter`、`remember`、`schedule`、`spawn_savant`、`spawn_deed` |
| `permission_overrides.sandbox` | network deny、破壊操作 deny、chaining deny、workspace escape deny、30 秒 timeout | Executor の sandbox 設定 |
| `threshold` | quiet hours 22:00–08:00、daily letters 20、social debt 3 | threshold 用の数値 |
| `core` | quota 30 秒、obsession timeout 600 秒、parse retries 10、thinking `medium` | core の time limit 等 |

## 強制される検証

`governance.allow_auto_model_switching` と `governance.allow_auto_tuning` は `false` 以外を指定すると config load 時に拒否されます。metronome の時間範囲、quiet hours の `HH:MM`、正の core timeout、permission mode、tool 名も検証されます。

この検証は設定値に対するものです。LLM 出力、外部 API 応答、OS の挙動を安全にする保証ではありません。

## 秘密情報

API key 等は YAML ではなく `SecretStore` に保存します。利用可能なら OS keyring、利用できなければ Demesne 下の暗号化 vault を使います。fallback では `secret_vault.enc` と復号鍵を含む `vault.pass` がローカルに作成され、いずれも owner-only permission を設定しようとします。

> OS keyring が使えない場合の vault は、同じローカルアカウントのファイル保護に依存します。共有端末、侵害済み端末、バックアップ先の安全性までは保護しません。

## provider binding

binding は purpose ごとの `provider:model` 文字列として config に保存されます。ProviderRegistry は OpenAI、Anthropic、Mistral、Ollama、NIM の endpoint 処理を持ち、コード内には OpenRouter 互換経路もあります。実際に completion できるかは endpoint、key、model ID、provider 側の API 変更に依存します。


## Autonomous operation

Configure `autonomy.action_policy` per tool with `auto`, `approval`, or `disabled`. The default policy permits unattended `speak` acts for ordinary channel replies, while `draft_letter` and every other non-listed act remain `approval` by default.
