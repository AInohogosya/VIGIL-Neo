# FAQ

## VIGIL は何ですか

ローカル Python パッケージです。LLM に prompt を送り、返された act を Executor が処理する core loop、CLI、Textual CUI、localhost Web ダッシュボード、Telegram/webhook 関連のコードを含みます。自律的に任意の仕事を完了する製品であることは、この実装だけからは言えません。

## 必要な Python バージョンは何ですか

`pyproject.toml` の宣言は Python `>=3.11` です。2026-08-16 に既存 virtual environment で pytest を実行したところ、309 件通過・1 件失敗でした。全対応 Python バージョンでの動作確認結果はここにはありません。

## VIGIL はモデルを自動変更・自動学習しますか

config の `allow_auto_model_switching` と `allow_auto_tuning` を有効にしようとすると load 時に拒否されます。一方、operator は CLI/CUI/Web の binding 操作を通じて provider/model を変更できます。

## どこにデータを保存しますか

既定 Demesne は `~/.local/share/vigil` です。config、Loom の JSONL、SQLite memory、vitals、creed、setup report、fallback secret vault などが保存される場合があります。詳細は[データとプライバシー](privacy-and-data.md)を参照してください。

## shell を安全に実行できますか

既定の sandbox は破壊的パターン、command chaining、workspace 外の cwd を拒否しようとします。しかし、実装は host OS の container/VM 隔離ではなく、`create_subprocess_shell` を利用します。信頼できない prompt や重要ファイルのある workspace での実行は避けてください。

## 問題が起きたら何をすればよいですか

まず `vigil doctor` と `vigil env verify` を実行し、Demesne、config、keyring、provider endpoint、ログを個別に確認してください。再現可能な最小手順、OS、Python version、実行コマンド、秘匿情報を除いた traceback を添えて issue を作成するのが有用です。
