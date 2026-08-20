# 05. Execution と安全制約

## Tool と risk

Cortex が Act を提案できることと、operator が tool を有効化したことは別です。Executor は type が `tools.enabled` にない場合、approval より前に `ToolDisabledError` で拒否します。

| type | group | risk | 効果 |
|---|---|---:|---|
| read/remember/schedule | files/memory/cognition | LOW | read、memory node、vow |
| speak/draft_letter/spawn_savant/spawn_deed | messaging/cognition | MEDIUM | 外部 reply、letter、subprocess/task |
| shell/edit/git | system/files | HIGH | command、file patch、Git |
| kill | system | CRITICAL | background task cancellation |

`risk_of` は params も検索し、`creed.md`、`providers.json`、`config.yaml`、`keyring`、`--force`、`hard reset`、`--hard` を含めば CRITICAL に昇格します。

## Approval

`Approval` は `approved/channel/by` です。PolicyGate は HIGH に decide callback の approved を要求し、CRITICAL には critical callback の approved **かつ non-empty channel** を要求します。callback 未設定は deny。AutoGate は HIGH を `auto-policy:core` で承認するが、configured critical channel がない CRITICAL は拒否します。GodGate は `god_gate:operator` で全 Act を承認します。

## Executor flow

`Executor` は resolved workspace/repo、MemoryStore、gate、sandbox、optional savant/speak/letter sink を持ちます。`execute(act)` は次の順序です。

1. risk と新しい Receipt を作る。
2. tool policy を検査し、shell は Sandbox validate を gate 前に実行。
3. HIGH/CRITICAL は gate request。
4. `_do_<type>` handler を await。
5. stdout/output を redact して各 4,000 字に切る。
6. 成功 MEDIUM act は best-effort Git auto-commit。
7. 全 exception を `exit_code=1` と redacted error に変換。
8. duration を記録し `memory.add_receipt` を必ず呼ぶ。

## Sandbox

Sandbox は container/VM ではなく、`asyncio.create_subprocess_shell` を軽量制約で囲むものです。

| restriction | default | 挙動 |
|---|---:|---|
| workspace | true | resolved cwd が workspace 外なら拒否 |
| destructive | false | destructive regex を拒否 |
| chaining | false | `$(`、backtick、`;`、`&&`、`||` を拒否 |
| network deny | true | `VIGIL_SANDBOX_NETWORK_DENIED=1`、`NO_PROXY=*` を設定 |
| timeout | 30 sec | kill し exit 124 と timeout text を返す |

environment は whitelist と explicit extra だけです。network deny は OS firewall ではありません。read-only `find/ls/stat/wc/cat/pwd` が cwd `/` を指定しても Executor は workspace に戻します。

`apply_edit` は target と unified-diff 内の全 path が workspace 内か resolve して確認します。非存在 file は parent を作り touch します。patch は unified diff または `{old,new}` replacement で、replacement anchor は一回だけ置換します。

## Handler contract

| handler | params / result |
|---|---|
| shell | command、optional cwd/timeout。sandbox の exit/stdout/stderr/duration |
| read | workspace 内 path。redacted content |
| edit | path + unified diff または `{old,new}` |
| remember | kind/name/content/salience、optional link |
| schedule | title + due/due_at + optional context |
| speak | sink 未bind なら receipt-only。bind 時は message ID |
| draft_letter | sink 未bind なら held。Threshold refusal は exit 1 |
| git | status/log/add/commit/branch/worktree/merge/diff/show の allowlist、60 sec |
| spawn_deed/kill | callable を task registry に登録、ID で cancel/await |
| spawn_savant | injected spawner 必須、distillate ID を返す |

MEDIUM auto-commit は `git add -A` と `git commit -m "vigil: <type> — <redacted reason>"` を best-effort で行い、失敗は元 Receipt を失敗にしません。Receipt、approval、redaction、pattern sandbox は事故低減策であり、敵対的 payload や侵害 host の完全隔離ではありません。
