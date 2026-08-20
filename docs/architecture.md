# アーキテクチャ

VIGIL は単一のローカル Python プロセスとして起動できるパッケージです。ここでいう「persistent」は、Demesne 以下へ状態を書き出す実装を指すだけであり、プロセス常駐、タスク完遂、応答品質、外部サービスの可用性を保証しません。

## 実装上の構成

| 層 | 主なモジュール | 現在の役割 |
|---|---|---|
| エントリーポイント | `vigil.cli` | Typer CLI、runtime 組み立て、CUI/Web/Telegram の起動 |
| 状態 | `common.demesne`、`common.loom`、`common.memorydb`、`common.config` | ディレクトリ、イベントログ、SQLite、YAML 設定を扱う |
| 中核 | `core.core`、`core.cortex`、`core.metronome`、`core.vitals` | tick、LLM への prompt、状態量、act の処理を調整する |
| 実行 | `executor.executor`、`executor.sandbox` | act を許可判定し、shell・file edit・memory 等を実行する |
| 入出力 | `cui.app`、`web.*`、`gateway.*` | CUI、localhost HTTP、Telegram と webhook 処理を提供する |
| 外部モデル | `providers.registry`、`providers.secrets` | provider binding、HTTP completion、秘密情報の読み書きを担う |
| 補助処理 | `sleep`、`undercurrent`、`gardener`、`savant` | 休止時処理、一定間隔の点検、記憶・専門 subprocess の機能を持つ |

## 実際の処理経路

`vigil run`、CUI、Web、Telegram はいずれも `_build_core_runtime()` を通じ、設定、秘密情報ストア、SQLite memory、Loom、Cortex、Executor、Sleep pipeline を生成します。CUI と Web は同じ runtime を共有でき、Web のチャット入力は core の event queue に送られます。

LLM が使えるのは、Cortex 用の provider/model binding と必要な endpoint・認証情報が有効な場合だけです。`--dry` は Cortex に LLM 関数を渡さずに loop を起動します。LLM の出力は act として parse され、Executor が許可モード、tool 有効化、sandbox 規則を確認してから処理します。LLM が常に有効な act を返すこと、または task を完了することは実装からは保証されません。

## 現在の制限

| 項目 | 実装上の現実 |
|---|---|
| 実行隔離 | shell は `asyncio.create_subprocess_shell` で実行される。sandbox はパターン検査・cwd・環境変数の制限であり、コンテナや VM ではない |
| ネットワーク遮断 | 既定では `VIGIL_SANDBOX_NETWORK_DENIED` と proxy 環境変数を設定するのみで、OS レベルの通信遮断は実装していない |
| 永続実行 | CLI の loop は端末プロセスに属する。サービス化は `env` の計画に含まれるが、常駐運用を自動的に保証しない |
| 外部チャネル | Telegram long polling と Discord/WhatsApp/WeChat webhook のコードがある。全チャネルを実環境で検証した記録はこのリポジトリにはない |
| モデル変更 | config の自動 model switching/tuning 有効化は load 時に拒否される。operator が UI/CLI で binding を変更できる経路はある |

詳細な構成の根拠は [`src/vigil/cli.py`](../src/vigil/cli.py)、[`src/vigil/executor/sandbox.py`](../src/vigil/executor/sandbox.py)、および [`tests/`](../tests/) にあります。
