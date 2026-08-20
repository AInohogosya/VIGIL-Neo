# 端末 UI（CUI）

CUI は `textual` で実装されています。`vigil` または `vigil cui` が起動経路です。通常の terminal 上で動く画面であり、GUI application や常駐 daemon ではありません。

## 画面にあるもの

中央には会話履歴と入力欄、上部には runtime の phase・provider・model、サイドバーには vitals、purpose binding、tick 数、Loom 件数、permission mode が表示されます。表示される値は runtime から polling した値で、外部サービスの実際の健康状態を網羅する監視画面ではありません。

## スラッシュコマンド

| 入力 | 処理 |
|---|---|
| `/help` | ヘルプを表示 |
| `/status` | 状態を chat に表示 |
| `/pause` / `/resume` | core の pause/resume を呼ぶ |
| `/models` / `/provider` | model / provider picker を開く |
| `/approvals` | pending approval を開く |
| `/mode` / `/tools` | permission mode / enabled tool の選択 UI を開く |
| `/web` / `/theater` / `/activity` / `/settings` | 対応する localhost surface の表示を試みる |
| `/sidebar` | sidebar の表示切替 |
| `/clear` | 表示上の chat 行を消去 |
| `/quit` | CUI を終了 |

未知の `/...` は system message として `unknown  try /help` を表示します。

## 主なキー操作

| キー | 操作 |
|---|---|
| `Ctrl+K` | command palette |
| `Ctrl+P` / `Ctrl+M` | provider / model picker |
| `Ctrl+G` | permission mode |
| `Ctrl+B` | sidebar 表示切替 |
| `Ctrl+A` | approvals |
| `Ctrl+W` | localhost surface を開く処理 |
| `Ctrl+T` / `Ctrl+L` / `Ctrl+S` | theater / activity / settings の表示を試みる |
| `Ctrl+Space` | pause/resume |
| `Escape` | modal を閉じる、または interrupt 処理 |

会話の復元は Loom のうち `cui` context の直近イベントを読み直す実装です。すべての会話、未完了の外部操作、provider 側の状態を完全に復元するものではありません。
