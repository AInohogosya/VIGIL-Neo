# Human-Cadence Agency

VIGIL の Human-Cadence Agency は、常時モデルを呼び続ける仕組みではありません。明示的に保存された **Engagement**、具体的な **Wake Condition**、有界な **Executive Activation**、決定的な **Policy**、構造化された **Verification**、ユーザー所有の **Communication Contract** を組み合わせ、再起動後にも継続できる責任ある協働を実現します。

> LLM は次の一手を提案できますが、許可を与えること、範囲を広げること、完了を証明することはできません。

## 安全な既定値

すべてのプロアクティブ機能は移行時に無効です。`agency.enabled = true` を設定しても、編集、シェル、Git、ネットワーク、通信の権限は新規に付与されません。各副作用は引き続き **Goal → Intent → Policy Decision → Tool Run → Artifact/Evaluation** を通過し、適切な Delegation Grant と承認が必要です。

```yaml
agency:
  enabled: false
  max_active_engagements: 2
  max_actions_per_activation: 6
  max_model_rounds_per_activation: 4
  max_activation_seconds: 300
  idle_poll_seconds: 30
  idle_chat_enabled: false
  idle_chat_context_key: cli:local:session_default
  require_explicit_autonomy_grant: true
  coding:
    enabled: false
    allowed_workspaces: []
    allow_commits: false
    allow_dependency_changes: false
    max_changed_files: 12
    max_diff_lines: 800
  communication:
    enabled: false
    default_initiative: responses_only
    quiet_hours_start: "22:00"
    quiet_hours_end: "08:00"
    timezone: Asia/Tokyo
    minimum_update_interval_minutes: 120
    maximum_autonomous_followups: 1
```

## 耐久的な作業状態

| 記録 | 用途 | 安全性の要点 |
|---|---|---|
| `Engagement` | 望む成果、完了基準、範囲、予算、現在の状態 | 単調増加する revision を比較更新し、競合 tick を拒否します。 |
| `EngagementStep` | 版管理された計画ステップ、依存関係、検証仕様 | 完了は receipt、artifact、ユーザー入力、承認済み観測だけで記録されます。 |
| `WakeCondition` | 時刻、ジョブ終了、返信、ファイル変更、承認、証拠などの再開条件 | 具体的なイベントまたは低コストの確認だけで起床します。 |
| `InitiativeProposal` | 「なぜ今この作業に注意を向けたか」の監査可能な理由 | Bazaar に候補を出すだけで、直接実行しません。 |
| `AttentionLease` | 同一 Engagement の同時進行防止 | 期限付きの SQLite lease で二重処理を防ぎます。 |
| `VerificationEvaluation` | 完了主張に対する構造化検証 | モデルの自信は証拠になりません。 |
| `CommunicationObligation` | 進捗・質問・完了報告などの約束 | 本文、重複抑止鍵、配信状態、不明結果を保存します。 |

Engagement の状態は `proposed → accepted → planning → active → waiting/verifying/blocked/needs_approval → terminal` と進みます。`completed`、`abandoned`、`failed` は terminal であり、未使用の wake condition は自動で取り消されます。

## イニシアティブと停止制御

Initiative Engine はモデル呼び出しを行いません。期限到来、ユーザー返信、承認解決、ジョブ終了、明示的な証拠追加、承認済みファイル範囲の変更などを Proposal に変換します。Proposal は優先度・緊急度・新証拠・ブロック解除価値を加点し、コスト・リスク・未解決性を減点して既存の注意選択に加わります。

`vigil autonomy pause` は新しい自律起動とプロアクティブ通信を即時に抑止します。すでに実行中の外部効果が失敗したと仮定したり、再送したりしません。

## アイドル会話

`agency.idle_chat_enabled = true` にすると、保留中の利用者入力・実行中思考・執着がなく VIGIL が暇な tick で「話しかけてもよい機会」を低優先度の Focus として Bazaar に渡します。固定タイマーは設けません。これは強制応答ではなく、Cortex が今送る意味があると自由に判断したときだけ既存の `speak` act を選べる有界な機会です。

既定は無効です。ユーザーの新しい入力、保留中の割込み、実行中思考、執着状態がある間は機会を渡しません。送信先は既存チャネル経路のまま `idle_chat_context_key` で指定します。

## コーディング能力

コーディングは任意の shell 操作ではなく、Engagement に紐づいた `CodingManifest` で制約されます。Manifest はワークスペース、リポジトリ、許可・禁止パス、命名済みテストコマンド、コミット・依存変更の可否、変更ファイル数、差分行数を定義します。

`coding_edit` は以下をすべて確認します。

1. ワークスペース外や禁止パスを拒否します。
2. 編集前の SHA-256 と置換アンカーを確認し、古い編集を拒否します。
3. 依存・ロックファイル変更を明示的な opt-in なしで拒否します。
4. 既存差分と投影差分の双方に対して差分・変更ファイル予算を適用します。
5. 実行は既存の高リスク承認、監査、受領書の内部で行います。

`coding_test` は Manifest に登録された argv だけを `exec` 形式で実行します。シェル構文、リダイレクト、チェーン、インタープリタ断片は受け付けません。

コーディングポリシーが有効な Executor では、汎用 `edit` と `shell` は拒否されます。Git は `status`、`log`、`diff`、`show` の読み取り専用操作だけを許可し、コードを生成する Savant の成果物も直接は書き込みません。コードの変更は必ず `coding_edit`、検証は必ず `coding_test` を通すため、Manifest のパス・ハッシュ・差分予算の制約を迂回できません。

## 通信

Communication Steward は、通信契約、静寂時間、最小更新間隔、重複本文、フォローアップ上限、recipient scope を確認します。通信は任意の経路に直接送信されず、`speak` Intent として Policy を通ります。配信不能または呼び出し後の不明結果は再送可能な失敗に変換されません。

非緊急の通信は quiet hours 後まで延期されます。ユーザーの返信は同一 context の保留フォローアップを取り消します。

## 運用面

| 面 | 操作 |
|---|---|
| CLI | `vigil engagement list/show/pause/resume/cancel/approve/budget`、`vigil autonomy status/pause/resume` |
| CUI | `/engagements`、`/engagement <pause|resume|cancel> <id>`、`/autonomy <status|pause|resume>` |
| Web API | `GET /api/engagements`、`GET /api/engagements/<id>`、`POST /api/engagements/control`、`GET/POST /api/autonomy` |

Web API の `POST /api/engagements/control` は `{"engagement_id": "eng_…", "action": "pause|resume|cancel", "reason": "…"}` を受け取ります。すべての Web API は既存のローカルダッシュボード能力トークンで保護されます。

## 再起動と不明結果

起動時、Lifecycle は active step の idempotency key から既存 Tool Run を再確認します。完了済み Tool Run が見つかればその証跡を再利用します。呼び出し後にプロセスが停止して結果を判定できない場合、step は `outcome_unknown`、Engagement は `blocked` と記録されます。VIGIL は外部効果を失敗扱いして再試行しません。

この実装は、継続性を private chain-of-thought ではなく、明示的・監査可能・権限分離された運用状態として保存します。
