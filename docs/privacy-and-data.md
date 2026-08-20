# データとプライバシー

## 保存される可能性があるデータ

保存先は Demesne で、既定は `~/.local/share/vigil` です。実装が作成・参照する主なパスは次のとおりです。

| パス | 内容 | 注意点 |
|---|---|---|
| `hearth/config.yaml` | 設定と provider binding | `SecretStore` 経由の key は書かない設計。ただし user が手編集で書けば防げない |
| `hearth/loom/loom.jsonl` | runtime/event の append-only ログ | 会話や act の内容を含みうる |
| `hearth/loom/dreams.jsonl` | sleep 処理の記録 | 内容は処理に依存する |
| `hearth/loom/webhook_seen.txt` | webhook event ID の重複防止記録 | 最大直近 10,000 行を読み込む |
| `hearth/creed.md` と `hearth/amendments/` | creed と修正記録 | operator/処理の書き込み対象 |
| `memory/memory.db` | SQLite memory、receipt、letter、vow 等 | ローカル DB。暗号化は実装していない |
| `hearth/vitals.json` | vitals | JSON ファイル |
| `hearth/setup_report.json` | bootstrap report | 環境情報を含む可能性がある |
| `vault/secret_vault.enc` と `vault/vault.pass` | keyring が使えない場合の秘密情報と復号鍵 | 同じローカル保存先に置かれる fallback |

実際に全パスが必ず生成されるわけではありません。起動した機能、secret backend、外部チャネル、実行の進行によって変化します。

## 外部送信

Cortex が provider binding を持つと、prompt を provider endpoint へ HTTP 送信します。Telegram を起動すると Bot API に接続します。Web server の webhook handler は Telegram 以外に Discord、WhatsApp、WeChat の入力・送信コードを持ちます。送信内容・保存期間・二次利用は各外部サービスの契約と設定に依存し、このリポジトリはそれを制御しません。

`vigil web` は localhost 以外の bind を拒否しますが、ブラウザ用 URL には起動時生成の token が query parameter として含まれます。URL の共有、履歴、スクリーンショット、proxy log で token が露出しないよう扱ってください。

## 秘密情報と保護の限界

SecretStore は OS keyring を優先し、利用不能なら Fernet で暗号化したローカル vault に fallback します。fallback vault の復号鍵も同じ Demesne 内にあるため、同一ユーザーのファイルを読める攻撃者や侵害済み OS に対する秘密保護にはなりません。ログ redaction も既知の secret 値の置換であり、すべての漏えい経路を防ぐ保証ではありません。

## 運用上の最低限

Demesne は個人用・アクセス制限された場所に置き、バックアップ先にも同等のアクセス制御を適用してください。不要になった test Demesne は `vigil env teardown` で対象 path を確認した上で削除し、provider key の失効も各 provider 側で行ってください。機密会話や credential を prompt、ファイル名、ログに渡さないでください。
