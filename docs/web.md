# VIGIL Web ダッシュボード

`vigil web` は Python 標準ライブラリの `ThreadingHTTPServer` でローカル dashboard を起動します。既定は `127.0.0.1:8787` です。CLI は `localhost`、`127.0.0.1`、`::1` 以外の `--host` を拒否します。

## 起動

```bash
vigil web
vigil web --port 9000 --no-browser
vigil web --lang ja
```

起動ごとにランダム token を作り、`http://127.0.0.1:<port>/?token=<token>` の形で URL をログ出力・ブラウザ起動に使います。`/api/` は token による認可を確認します。静的な root asset は API token の対象外です。これは localhost 利用を前提にした保護であり、公開ネットワーク向けの認証基盤ではありません。

## 実装済みの画面/API

| 区分 | 実装されているもの |
|---|---|
| 静的 UI | `index.html`、`app.js`、`style.css`、音声/asset、背景画像を配信する |
| 状態取得 | `/api/status`、`/api/hub`、`/api/config`、`/api/permissions`、`/api/secrets`、`/api/bindings`、`/api/providers`、`/api/models`、`/api/transcript`、`/api/approvals` |
| イベント | `/api/stream` の SSE、`/api/activity/clear` |
| 操作 | `/api/chat`、`/api/pause`、`/api/config`、`/api/secrets`、`/api/lang`、`/api/permissions`、`/api/bind`、`/api/operator-action`、`/api/open-cui` |
| webhook | Telegram、Discord、WhatsApp、WeChat の handler/検証処理 |

API が存在することは、任意の操作が成功することを意味しません。`/api/models` は provider への到達・key・endpoint に依存し、chat は core runtime が起動済みである必要があります。webhook は token/signature 等の設定と外部から localhost へ到達する仕組みを別途必要としますが、`vigil web` 自体は tunnel や reverse proxy を作成しません。

## 状態と制限

Web は CUI と同じ runtime に接続できる UI surface です。別 worker、独立した queue、持続的な server process を実装するものではありません。`Ctrl+C` で server を止めると SSE と画面操作は切断されます。token、会話、設定変更、approval 操作の安全な共有・監査・権限分離は提供しません。

Web の入力は、core の act/approval/config 操作に到達しうるため、個人の localhost 環境だけで利用し、URL token を第三者に渡さないでください。
