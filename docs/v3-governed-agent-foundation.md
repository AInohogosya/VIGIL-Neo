# VIGIL v3 Governed Agent Foundation

## 目的

この文書は、`VIGIL — 汎用自律AIエージェント基盤 完全実装仕様書` に記載された閉ループを、既存のローカル Python ランタイムへ段階的かつ後方互換に導入するための実装設計である。既存の `VigilCore`、`Executor`、`MemoryStore`、`Loom` は維持し、モデル出力を直接実行する経路を、構造化された Goal / Plan / Intent / Policy / Verification の経路へ置き換える。

## 現状との差分

既存実装は、会話イベント、再起動可能な文脈、リスク分類、承認ゲート、ローカル監査、メッセージ送信制御を備える。一方、単一の長期目標を中心とする状態機械、能力ごとの宣言契約、Action Intent と Policy Decision の永続的な因果関係、根拠付きの World Model、多層記憶の昇格審査、冪等なジョブ実行、評価結果に基づく回復は統一されたドメインモデルとしては存在しない。

| 仕様上の責務 | 導入する実装 | 既存基盤との接続 |
| --- | --- | --- |
| Goal Session / 状態機械 | `vigil.agent.models` と `GoalOrchestrator` | `VigilCore` の focus ごとに相関ID付き Goal を開始・再開する。 |
| 永続データ / Trace | SQLite の追加テーブルと `GovernanceStore` | `MemoryStore.db` の直列トランザクションを再利用する。 |
| Capability Registry | バージョン付き Manifest と builtin 登録 | 実体の実行は既存 `Executor` を利用する。 |
| Action Intent / Policy | 構造化 Intent、Grant、理由コード付き Decision | `Executor.execute()` 前に必ず評価する。 |
| Outbox / 通信抑制 | message Intent と Outbox Job | 既存の `Threshold` に加えて、`silent` を決定論的に拒否する。 |
| Verification / Evidence | Tool Run、Artifact、Evaluation、Evidence Link | Receipt、監査JSONL、成果物ハッシュを一つの Trace へ接続する。 |
| Memory / Learning | Memory Proposal Governor と Improvement Proposal | Preference の自動昇格、Policy / Grant の自動適用を禁止する。 |
| 再試行 / 重複防止 | Durable Job と Intent idempotency key | 実行前後の記録により、同一 Intent の重複副作用を防止する。 |

## 非交渉の不変条件

外部副作用は必ず Action Intent、Policy Decision、Tool Run、Audit Event に紐付く。モデル出力やWebページ本文などの非信頼データは、Grant、Policy、Preference を変更できない。`silent` 通信モードでは agent-originated message Intent を送信せず、承認が必要な処理は hold とする。公開・不可逆な操作は、適切な Grant、必要な根拠、承認、冪等性を満たさない限り実行しない。

## 実装単位

新設する `vigil.agent` パッケージは、ドメインモデル、SQLite リポジトリ、Capability Registry、Policy Engine、Memory Governor、Circuit Breaker、Durable Job Queue、Goal Orchestrator を含む。これらは外部I/Oを持たない決定論的な基盤として設計し、モデル推論と既存 `Executor` は外側のアダプタに保つ。

`VigilCore` は、入力 focus を Goal Session に関連付け、各 Act を Intent として認可してから実行する。実行終了後には Receipt を Tool Run として記録し、Artifact と Evaluation を生成してから状態を反映する。既存 `Executor` は最終防衛線として残し、HIGH / CRITICAL の操作をユーザー起点・自律起点の別なく明示同意なしに通さないよう修正する。

## 移行と互換性

既存の SQLite データベースには追加専用の `CREATE TABLE IF NOT EXISTS` スキーマを使用する。既存の MemoryStore、Loom、Receipt、Approval Gate の読み書き形式は変更しない。既存の CUI、Web、Telegram、CLI から生成される Act は、起動時に作られる `GoalOrchestrator` を経由する。古い直接呼び出しは API 互換性のため残すが、通常ランタイムの外部副作用は新経路を使用する。

## 検証戦略

ユニットテストでは、状態遷移、Intent 検証、Grant 照合、silent 拒否、未検証仮説による不可逆操作の抑制、冪等キー、Memory Governor、Improvement Proposal を検証する。統合テストでは、Goal の再起動、allow 後だけの実行ジョブ作成、二重配送時の一回実行、Receipt から Evaluation までの根拠鎖、Circuit Breaker による pause を検証する。既存の Executor ゲーティング回帰も修正し、全テスト、Ruff、Mypy を実行する。

## 今回の実装境界

今回の変更は、仕様の Phase 0 から Phase 4 の**実行可能なローカル基盤**を導入する。既存の Mission Control UI はそのまま維持するが、新しい操作面は同じリポジトリに保存されるサービスAPIを通じて利用できるようにする。新規の外部サービス接続、公開操作、任意コードのバックグラウンド常駐化は追加しない。これにより、能力パックは以後同じ安全境界へ登録できる。
