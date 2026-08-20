# 02. データモデルと永続化

## 共通 schema

以下は `slots=True` 相当の dataclass です。各型は `to_dict()` を持ち、JSON は `json.dumps(..., sort_keys=True)` で直列化します。`SensorEvent.from_dict()` は同名 field を constructor に渡す strict restore です。

| 型 | 必須 field | default |
|---|---|---|
| `SensorEvent` | `source`, `channel`, `context_key`, `timestamp`, `salience` | `payload={}`、`dedup_key=""`、`event_id=""` |
| `Tick` | `tick_id`, `timestamp`, `arousal`, `interval_seconds`, `pending_events_count` | `active_obsession=None` |
| `Urge` | `urge_id`, `source_op`, `title`, `salience` | `payload={}` |
| `Act` | `type`, `reason` | `params={}`。reason は空白でも不可 |
| `Thought` | `thought`, `reasoning` | `acts=[]` |
| `Receipt` | `receipt_id` | `act=None`、`exit_code=0`、`risk_class="LOW"`、空 text、`diff_hashes={}` |

`Receipt.ok` は `exit_code == 0 and not error` です。`Receipt.to_dict()` は非 null Act を nested dictionary にします。

Act type は `shell`、`edit`、`read`、`remember`、`spawn_deed`、`spawn_savant`、`speak`、`draft_letter`、`schedule`、`git`、`kill` の固定集合です。validation は unknown type、空 reason、shell の空 command、edit の path/patch 欠落を拒否します。source edit は placeholder（`...`、`<code>`、TODO 等）を拒否し、具体的 code を要求します。JS は object patch/ESM/syntax balance を検査します。

Loom kind は `thought`、`act`、`event`、`setup`、`deed`、`urge`、`obsession_enter`、`obsession_exit`、`letter`、`letter_rejected`、`sleep`、`dream`、`vitals`、`murmur`、`identity_link`、`grudge`、`brane`、`tombstone` です。

## SQLite contract

DB は `<demesne>/memory/memory.db` です。`SqliteStore.open` は parent を作り、`check_same_thread=False`、dictionary row factory、single internal lock を使います。初期化時に以下を実行します。

```sql
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
```

`execute`、`executemany`、`query`、`query_one`、`transaction` は同じ lock で直列化します。transaction は exception 時 rollback します。

```sql
CREATE TABLE nodes (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('concept','fact','event','person','code_entity')), name TEXT NOT NULL, content TEXT NOT NULL, salience REAL NOT NULL DEFAULT 0.5, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, properties TEXT);
CREATE TABLE edges (id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE, target TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK(kind IN ('causes','improves','contradicts','belongs_to')), weight REAL NOT NULL DEFAULT 1.0, created_at TEXT NOT NULL);
CREATE TABLE beliefs (id TEXT PRIMARY KEY, claim TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.5, evidence TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'memory', salience REAL NOT NULL DEFAULT 0.5, created_at TEXT NOT NULL);
CREATE TABLE urges (id TEXT PRIMARY KEY, urge_id TEXT NOT NULL UNIQUE, source_op TEXT NOT NULL, title TEXT NOT NULL, salience REAL NOT NULL, payload TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL);
CREATE TABLE deeds (id TEXT PRIMARY KEY, deed_id TEXT NOT NULL UNIQUE, act_type TEXT NOT NULL, params TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'pending', receipt_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE receipts (receipt_id TEXT PRIMARY KEY, act_type TEXT NOT NULL, risk_class TEXT NOT NULL, exit_code INTEGER, summary TEXT NOT NULL DEFAULT '', duration_ms INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
```

```sql
CREATE TABLE identities (id TEXT PRIMARY KEY, canonical TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL DEFAULT '', verified_at TEXT, created_at TEXT NOT NULL);
CREATE TABLE channel_links (identity_id TEXT NOT NULL REFERENCES identities(id) ON DELETE CASCADE, channel TEXT NOT NULL, external_id TEXT NOT NULL, context_key TEXT NOT NULL, linked_at TEXT NOT NULL, PRIMARY KEY(channel, external_id));
CREATE TABLE challenge_tokens (token TEXT PRIMARY KEY, from_platform TEXT NOT NULL, from_external_id TEXT NOT NULL, issued_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL, detail TEXT);
CREATE TABLE context_registry (context_key TEXT PRIMARY KEY, last_seen TEXT NOT NULL, attributes TEXT NOT NULL DEFAULT '{}');
CREATE TABLE cui_sessions (id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE, context_key TEXT NOT NULL, created_at TEXT NOT NULL, last_active TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open');
CREATE TABLE letters (id TEXT PRIMARY KEY, letter_id TEXT NOT NULL UNIQUE, context_key TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL, pressure TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'draft', attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, delivered_at TEXT);
CREATE TABLE vows (id TEXT PRIMARY KEY, vow_id TEXT NOT NULL UNIQUE, context_key TEXT NOT NULL, title TEXT NOT NULL, due_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL);
CREATE TABLE proposals (id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE, suggested_by TEXT NOT NULL, reason TEXT NOT NULL, current_model TEXT NOT NULL, proposed_model TEXT NOT NULL, purpose TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending_approval', created_at TEXT NOT NULL, resolved_at TEXT);
CREATE TABLE dreams (id TEXT PRIMARY KEY, dream_id TEXT NOT NULL UNIQUE, grammar TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE scd_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
```

## MemoryStore API

| domain | method | 契約 |
|---|---|---|
| graph | `add_node/add_edge/get_node/neighbors/random_node/random_walk/search_nodes/decay_salience` | salience は 0..1、edge は node FK |
| urge/deed | `add_urge/set_urge_status/open_urges/add_deed/set_deed_status` | urge/deed ID は unique |
| receipt | `add_receipt` | receipt ID は replace、stderr summary は redact/200 字 |
| identity | `ensure_identity/link_channel/identity_by_link/issue_challenge/verify_challenge` | challenge は one-time、期限/used は None |
| letter | `create_letter/letter_by_id/set_letter_status/letters_in_window/deliver_letter` | attempts/delivered timestamp を維持 |
| other | `audit/touch_context/create_vow/create_proposal/resolve_proposal/add_dream` | governance と background cognition の durable record |

## Loom と context JSON

Loom は `hearth/loom/<UTC-date>.jsonl` です。一行ごとに `{timestamp, kind, content, context_key, phase, meta}` を append します。破損行は window read 全体を失敗させません。

`state.json` は `last_tick_id`、`last_tick_iso`、`obsession_focus`、`tick_count`、`last_sleep_iso` を持ちます。`context.json` は `saved_at`、state、vitals snapshot、Focus dict 配列の candidates、最大 16 件の context keys、最終 flush では直近 12 件の loom window を持ちます。復元時は state/vitals を読んだ後、`context.json` で上書きします。
