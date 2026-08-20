# クイックスタート

この手順はローカルで CLI を確認するための最短経路です。provider 接続、メッセージ送信、バックグラウンド運用を成功させる手順ではありません。

## 要件

Python `>=3.11` と `pip` が必要です。外部モデルを使う場合は、対象 provider の endpoint、利用可能な model、認証情報、ネットワーク接続も必要です。Ollama/NIM はそれぞれローカルまたは指定した endpoint を別途起動している必要があります。

## インストール

```bash
git clone <repository-url> VIGIL
cd VIGIL
python3 -m venv .venv
./.venv/bin/python -m pip install -U pip
./.venv/bin/python -m pip install -e '.[tests]'
./.venv/bin/vigil --help
```

`vigil --help` が表示できれば、entry point と依存関係の最小確認は終わりです。

## 初回起動

```bash
./.venv/bin/vigil up
```

`up` は既定で `~/.local/share/vigil` を Demesne として使います。存在しなければ bootstrap を試み、CUI を起動します。provider key が無い場合は入力を求めることがあります。キー入力を避けて画面だけを起動したい場合は `--no-prompt`、別の保存先を使う場合は `--demesne /path/to/demesne` を使います。

provider/model を選択する経路は次です。

```bash
./.venv/bin/vigil setup
```

この wizard が扱うのは cortex 用 binding です。入力した key の保管先は OS keyring または fallback vault であり、`config.yaml` には書かれません。

## 外部モデルを呼ばない確認

```bash
./.venv/bin/vigil run --dry --ticks 1
```

これは Cortex に provider 呼び出し関数を渡さず、1 tick で終わります。LLM 応答、tool 実行、Web、Telegram を検証するものではありません。

## 停止と診断

CUI/loop は `Ctrl+C` で停止できます。問題がある場合は次を実行します。

```bash
./.venv/bin/vigil doctor
./.venv/bin/vigil env verify
```

両者は失敗原因の一部を表示しますが、provider 側の障害、ネットワーク、OS keyring、実際の権限を完全に診断するものではありません。
