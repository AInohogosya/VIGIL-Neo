# CLI リファレンス

以下は、作業ツリーの `./.venv/bin/vigil --help` で確認したコマンドです。個々の command が外部サービスまで成功するかは、Demesne、秘密情報、ネットワーク、provider の状態に依存します。

## グローバル

| 呼び出し | 実装上の動作 |
|---|---|
| `vigil` | 引数なし時は `up` callback を実行する |
| `vigil --version` / `vigil version` | パッケージ version を表示する |
| `vigil --help` | Typer の help を表示する |

## コマンド

| コマンド | 主なオプション | 実装上の動作 |
|---|---|---|
| `vigil up` | `--demesne/-d`、`--no-prompt`、`--skip-setup` | Demesne が無ければ bootstrap を試み、その後 CUI を起動する。provider key が無い場合は通常 prompt を出す |
| `vigil setup` | `--provider`、`--model` | cortex binding を対話的に更新する。CLI が選択できるのは `openai`、`anthropic`、`mistral`、`ollama`、`nim` |
| `vigil doctor` | `--json`、`--demesne` | 環境・Demesne・binding 等の検査結果を表示する。失敗時は exit 1 |
| `vigil status` | `--json`、`--demesne` | Demesne、bootstrap stage、binding、vitals、Loom 件数を表示する |
| `vigil run` | `--ticks N`、`--dry`、`--demesne` | UI なしで core loop を実行する。HIGH act は terminal prompt、CRITICAL act は拒否する |
| `vigil cui` | `--demesne` | 既存 Demesne に対して CUI を起動する。bootstrap や key prompt はしない |
| `vigil web` | `--host`、`--port/-p`、`--no-browser`、`--lang`、`--demesne` | dashboard を起動する。`--host` は localhost アドレス以外を拒否する実装 |
| `vigil deliberate` | `start` / `list` / `pause` / `resume` / `stop` / `updates`、`--topic`、`--context`、`--every-minutes`、`--min-update-minutes` | 長期テーマの再検討セッションを永続化・管理する。実際の再検討は自律実行が有効な通常ランタイムで行う |
| `vigil telegram` | なし | `VIGIL_TELEGRAM_TOKEN` または保存済み `telegram:api_key` を用い long polling を開始する |

## `vigil env`

| サブコマンド | 現在の役割 |
|---|---|
| `probe [--json]` | 環境を読むだけの調査 |
| `plan [--json]` | bootstrap step の計画表示 |
| `setup [--yes] [--demesne] [--json]` | consent を取りながら bootstrap を実行する。`--yes` は LOW/MEDIUM の user-scoped step のみ自動承認する |
| `verify [--json] [--demesne]` | acceptance probe を実行する |
| `repair [--yes] [--demesne]` | 未完了 step を再実行する |
| `report [--json]` | `hearth/setup_report.json` を表示する |
| `status [--json] [--demesne]` | Demesne と stage を表示する |
| `teardown [--demesne]` | Demesne を削除する。確認を要求する破壊的操作 |

> `env setup` の step 名には venv、依存関係、Redis、keyring、local model、service、TLS などが含まれます。ただし、OS・権限・同意・依存ツールの状態によって実行結果は変わります。全環境で構築できるという意味ではありません。
