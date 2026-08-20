# 01. システム契約、package、Demesne

## 配布と起動点

distribution 名は `vigil`、version は `1.0.0`、Python requirement は `>=3.11` です。Hatchling build backend を使う `src/` layout とし、console script は必ず `vigil = vigil.cli:main` とします。import 時に server、provider client、background task を開始してはいけません。

| dependency | 用途 |
|---|---|
| `textual>=0.73.0` | CUI と modal |
| `typer>=0.12.0` | CLI |
| `PyYAML>=6.0.1` | Config YAML |
| `httpx>=0.27.0` | provider/channel HTTP |
| `cryptography>=43.0.0` | WeChat AES 等 |
| `keyring>=25.0.0` | secret store |
| `prometheus-client>=0.20.0` | metric |
| `platformdirs>=4.2.0` | platform path 補助 |
| optional `redis>=5.0.0` | Redis Streams queue |

推奨 package 構成は `common`（schema/config/storage）、`bootstrap`、`core`、`sensorium`、`executor`、`providers`、`gateway`、`sleep`、`undercurrent`、`gardener`、`savant`、`cui`、`web`、および `cli.py`/`surface.py` です。I/O を import side effect にせず、factory/runtime に閉じます。

## Demesne

Demesne は VIGIL が所有する local state root です。`Config.demesne_root` が指定し、既定は `~/.local/share/vigil` です。`scaffold_demesne(root)` は idempotent で、既存 state を消去しません。

```text
<demesne>/
├── hearth/
│   ├── creed.md
│   ├── vitals.json
│   ├── state.json
│   ├── context.json
│   ├── providers.json
│   ├── setup_report.json
│   ├── loom/
│   ├── amendments/
│   ├── scars/
│   ├── graveyard/
│   ├── grudges/
│   └── kiln/
└── memory/
    └── memory.db
```

| path | writer | 方式 | 優先度 |
|---|---|---|---|
| `hearth/creed.md` | scaffold / explicit amendment | 初回 create、通常 edit は拒否 | 規則本文 |
| `hearth/vitals.json` | Vitals | atomic replace | context があれば context より低い |
| `hearth/state.json` | VigilCore | atomic replace | context があれば context より低い |
| `hearth/context.json` | VigilCore | atomic replace | **authoritative** |
| `hearth/loom/*.jsonl` | Loom | append + flush | audit / sleep input |
| `memory/memory.db` | SqliteStore | WAL transaction | domain record の正 |
| `hearth/providers.json` | ProviderRegistry | temp + replace | Config defaults より優先 |

初期 subdirectory は `hearth/loom`、`hearth/amendments`、`hearth/scars`、`hearth/graveyard`、`hearth/grudges`、`hearth/kiln`、`memory` です。初回だけ creed と vitals を作ります。初期 vitals は drives（curiosity `.72`、craft `.85`、order `.60`、grudge `.40`、beauty `.30`、company `.20`、consequence `.90`、understanding `.65`）、mood `focused`、arousal `.65`、fatigue `.35`、sleep pressure `.28`、obsession false です。

`check_demesne(root)` は `hearth/creed.md` と `memory/memory.db` の両方があるときだけ true です。単なる directory 存在は有効 Demesne ではありません。

## Append-only と tombstone

sacred path は `hearth/loom`、`hearth/amendments`、`hearth/scars`、`hearth/graveyard` です。`AppendOnlyGuard.check_mutation(path)` は sacred directory および子孫への truncate/overwrite/delete を `AppendOnlyViolationError` で拒否します。append API は redaction、末尾 newline、flush、`fsync` を実行します。

削除が必要な entity は消さず、`hearth/graveyard/death_<YYYYMMDD_HHMMSS>.json` に tombstone を追記します。record は `timestamp`、`entity`、`cause`、`recoverable_seed` を持ちます。Linux では `chattr +a` を best-effort で試みますが、macOS は code guard のみです。

## Context と runtime 所有権

全 event、message、letter、identity link、CUI session は `context_key` を持ちます。既定 CLI key は `cli:local:session_default` です。group/thread は direct message と別 key にします。Core は最近 key 最大 16 件を `context.json` に保存します。

`_build_core_runtime()` 相当の唯一の factory が Config、SecretStore、SQLite/MemoryStore、Loom、Sensorium、Metronome、Vitals、Bazaar、Cortex、Executor、SleepPipeline、ProviderRegistry、Gateway を一回だけ組み立てます。CUI/Web が同時にあっても独立 Core を作らず、共通 runtime に event を注入します。

停止時は新規 tick を止め、in-flight thought task を最大約 2 秒 shield して待ち、残れば cancel します。その後 `persist_state()` と `persist_context(include_loom=True)` を呼びます。例外 path にも同じ cleanup を置きます。
