# VIGIL 再構築仕様書

この文書群は、VIGIL `1.0.0` の現行実装を**ソースコードを読まずに再構築する**ための技術仕様書です。対象は Python 3.11 以上で動くローカル single-operator アプリケーションです。CLI、Textual CUI、localhost Web dashboard、LLM provider、メッセージング channel、SQLite を一つの認知 runtime として統合します。

> **設計目標:** ユーザー入力を待つだけのチャットボットではなく、独立した metronome で tick するプロセスとして実装する。ただし、モデル変更・破壊的操作・外部への送信には明示的な同意または制約を置く。

## 読む順序

| 順序 | 文書 | 確定するもの |
|---:|---|---|
| 1 | [01-system-contract.md](01-system-contract.md) | package、起動点、Demesne、runtime 所有権 |
| 2 | [02-data-and-persistence.md](02-data-and-persistence.md) | dataclass、SQLite DDL、JSON/Loom/secret の保存形式 |
| 3 | [03-configuration-bootstrap-providers.md](03-configuration-bootstrap-providers.md) | YAML、bootstrap、provider binding、retry、governance |
| 4 | [04-cognitive-runtime.md](04-cognitive-runtime.md) | Sensorium、Metronome、Cortex、VigilCore、sleep |
| 5 | [05-execution-and-safety.md](05-execution-and-safety.md) | Act、risk、approval、sandbox、Receipt |
| 6 | [06-gateway-and-channels.md](06-gateway-and-channels.md) | queue、Threshold、adapter、webhook、identity |
| 7 | [07-surfaces-cli-cui-web.md](07-surfaces-cli-cui-web.md) | CLI、CUI、Web API、SSE、static UI |
| 8 | [08-build-and-acceptance.md](08-build-and-acceptance.md) | 実装順、テスト、manual smoke、限界 |

## 全体構造

```mermaid
flowchart LR
  U[CLI / CUI / Web / Channel] -->|SensorEvent| S[Sensorium]
  S --> C[VigilCore]
  C --> B[Bazaar + Vitals]
  C --> X[Cortex]
  X -->|Thought: Act[]| E[Executor]
  E --> R[Receipt + SQLite]
  C --> L[Loom append log]
  C --> M[(SQLite Memory)]
  C --> P[Sleep / Undercurrent / Gardener]
  G[Gateway] --> S
  G --> T[Threshold + DeliveryRouter]
  T --> A[Channel adapters]
  W[WebRuntime] --> C
```

全入力は `SensorEvent` に正規化されます。Core は tick ごとに Focus を選び、Cortex が返す `Thought(thought, reasoning, acts)` を処理します。各 Act は Executor の tool policy、risk、approval、sandbox を通り、成功・失敗を問わず Receipt を保存します。

## 不変条件

| ID | 要件 | 実装への影響 |
|---|---|---|
| I-01 | `hearth/loom`、`amendments`、`scars`、`graveyard` は append-only | overwrite/delete を拒否し、追記 API のみを使う |
| I-02 | model auto switching/tuning は禁止 | Config load 時に有効化値を拒否し、binding 変更に consent channel を要求 |
| I-03 | user event は静かに消えない | provider/parse failure 時に明示的な silence 以外は fallback reply |
| I-04 | CRITICAL Act は named channel の明示承認なしに実行しない | boolean true だけでは不十分 |
| I-05 | 全 Act に Receipt を残す | handler exception も failure Receipt に変換 |
| I-06 | context は混線させない | event、letter、identity、session に `context_key` を通す |
| I-07 | Web mutating API は capability token が必要 | `/api/*` を token/Bearer で検証 |
| I-08 | pause は in-flight action を cancel しない | future tick と queued work 消費だけを抑止 |

## 再構築範囲

| 領域 | 必須 | 必須ではないもの |
|---|---|---|
| runtime | async tick、restart、pause/resume、liveness reply | OS service としての常駐保証 |
| memory | SQLite WAL、graph/urge/deed/receipt/identity/letter/vow/proposal/dream | vector DB、cloud sync |
| tools | shell/read/edit/remember/schedule/speak/letter/git/deed/savant | container/VM による完全隔離 |
| surface | CLI、CUI、token 付き localhost dashboard | public multi-user auth |
| channel | adapter interface、webhook/long polling | tunnel、reverse proxy、SaaS 稼働保証 |

この仕様は repository 内の `pyproject.toml`、`src/vigil/`、`tests/` を実装根拠として整理したものです。外部 provider API は変わりうるため、再実装時は provider 公式仕様も確認してください。
