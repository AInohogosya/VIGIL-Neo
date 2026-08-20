# 07. CLI、CUI、Web Surface

すべての surface は共通 runtime を利用します。UI ごとに Core を新規作成せず、event を注入し status/transcript/approval を購読します。

## CLI

console entrypoint は `vigil.cli:main` です。

| command | 主な option | contract |
|---|---|---|
| `vigil up` | demesne/no-prompt/skip-setup | bootstrap 後 CUI。key がなければ prompt |
| `setup` | provider/model | operator consent で cortex binding を変更 |
| `doctor` | json/demesne | environment/binding/state check。failure は exit 1 |
| `status` | json/demesne | Demesne/stage/binding/vitals/Loom count |
| `run` | ticks/dry/demesne | UI なし loop。dry は LLM 未接続、negative ticks は拒否 |
| `cui` | demesne | bootstrap/prompt なしで既存 Demesne CUI |
| `web` | host/port/no-browser/lang/demesne | localhost host のみ許可 |
| `telegram` | - | env/keyring token で long polling |
| `env` | probe/plan/setup/verify/repair/report/status/teardown | bootstrap |

run の terminal policy は HIGH confirmation、CRITICAL refusal です。JSON output は automation 用なので装飾と混ぜません。

## CUI

Textual App は status bar、metrics、event/Loom feed、chat input、command palette、picker/tools/approval modal を持ちます。headless renderer は狭い terminal でも status frame を返します。

| component | contract |
|---|---|
| PromptInput | Enter で user text を shared runtime へ送る |
| status | mode/provider/model/arousal/fatigue/sleep/queue/obsession/pause |
| tool picker | canonical tool set を Config/Executor へ反映 |
| approval center | pending proposal approve/deny、二重 resolve 拒否 |
| chat bridge | user message を SensorEvent、speak result を transcript |

CUI approval は consent channel `cui` を使い、session/context key を SQLite に保存・touch します。

## Web server と API

DashboardServer は ThreadingHTTPServer、`daemon_threads=True`、`allow_reuse_address=True` です。default bind は `127.0.0.1:8787`。起動ごとに `secrets.token_urlsafe(32)` の capability token を作り `/?token=<token>` を開きます。`/api/*` は query token または Bearer token が必須、static asset は不要です。

security header は nosniff、DENY frame、no-referrer、same-origin CSP、JSON の no-store です。CORS wildcard を追加せず、JSON request 上限は 64 KiB です。

| method | endpoint | contract |
|---|---|---|
| GET | status/hub/config/permissions/secrets/bindings/providers/transcript/approvals | runtime snapshot。secret value は返さない |
| GET | `/api/models?provider=x` | models/error。catalog error は 400/503 |
| GET | i18n/stream | translations と SSE hub event |
| POST | chat/pause | web SensorEvent、pause boolean |
| POST | config/secrets/lang/permissions/bind | runtime setting/model mutation 後 state.sync |
| POST | approvals/id | decision/approved boolean。不存在/resolve 済みは 404 |
| DELETE | secrets/key | secret deletion |
| GET/POST | webhook/whatsapp/discord/wechat | provider verify/signature。API token は使わない |

WebRuntime は Config/SecretStore/ProviderRegistry/MemoryStore/Core/Gateway の facade です。mutation 後に `hub.emit({"type":"state.sync"})` を送ります。

## Static UI

`index.html`、`app.js`、`style.css` は package static directory から直接配信します。front-end は i18n、status、transcript、config editor、permission/tool picker、provider/model selector、approval pane、activity feed、pause、notification sound、keyboard shortcut を持ちます。client は API request に token を付け、401 で操作を停止します。provider key を localStorage に保存しません。
