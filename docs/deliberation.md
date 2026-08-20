# 継続検討

継続検討は、ユーザーが指定したテーマを VIGIL が時間を置いて再検討するための機能です。これは内部推論の逐語表示ではありません。VIGIL は前回までの**ユーザー向け検討ログ**を読み、仮説の更新・反証・重要な未解決点があると判断した場合だけ、短い進捗報告を送ります。

## 基本原則

各セッションはユーザーが作成・一時停止・再開・終了します。送信先、検討頻度、更新通知の最小間隔はセッションごとに保存され、再起動後も維持されます。`silent` 通信モード、既存のポリシー、送信先の権限、通知最小間隔は常に優先されます。

VIGIL が自律的に事実を捏造したり、毎回必ず通知したりすることはありません。進展がない場合、送信せずに次回の検討時刻だけ更新します。

## セッションの作成

標準の CUI へ報告するセッションは、次のように作成します。

```bash
vigil deliberate start \
  --title "AIの未来" \
  --topic "AIの未来を長期的に検討し、雇用・教育・安全保障への影響を比較する" \
  --every-minutes 30 \
  --min-update-minutes 15
```

Telegram などの外部チャネルへ送る場合は、対象チャネルの既存の conversation context を明示します。

```bash
vigil deliberate start \
  --title "AIの未来" \
  --topic "AIの未来を継続的に考える" \
  --context "telegram:dm:<chat-id>" \
  --every-minutes 60
```

セッションを作成した後、CUI、Web、Telegram のいずれかで VIGIL の通常ランタイムを稼働させてください。自律実行が有効な間、スケジューラが期限を迎えたセッションをコアへ投入します。

## 管理

| 操作 | 例 |
|---|---|
| 一覧 | `vigil deliberate list` |
| 一時停止 | `vigil deliberate pause --session-id delib_…` |
| 再開 | `vigil deliberate resume --session-id delib_…` |
| 終了 | `vigil deliberate stop --session-id delib_…` |
| 送信済みログ | `vigil deliberate updates --session-id delib_…` |

一時停止中は新しい検討ジョブを投入しません。終了したセッションは再開できません。通知の最小間隔内に生成された候補は、送信せずに Loom へ抑制理由だけが記録されます。

## 送信される形式

ユーザーに見せる更新は、次の4項目を基本とします。

```text
AIの未来 — 検討ログ

仮説更新: …
根拠: …
不確実性: …
次の問い: …
```

この形式は、ユーザーが結論に至るまでの**検証可能な経過**を追えるようにするためのものです。モデルの隠れた推論トークンや生の Chain-of-Thought は保存・送信しません。
