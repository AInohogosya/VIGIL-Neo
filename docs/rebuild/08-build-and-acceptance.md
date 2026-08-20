# 08. 実装順序と受入条件

## 実装順

1. common schema、Clock、naming、redaction、errors と Act validation。
2. Demesne scaffold、atomic write、append-only guard、SQLite/MemoryStore、Loom/context。
3. Config、SecretStore、ProviderRegistry と fail-closed governance。
4. Sensorium、Vitals、Metronome、Bazaar、Cortex parser を fake clock/LLM で検証。
5. Sandbox、ApprovalGate、Executor、Receipt persistence。
6. VigilCore を組み、restart/pause/fallback/tool continuation/sleep failure を integration test。
7. Gateway/Threshold/Router/adapter を fake HTTP client で検証。
8. CLI/CUI/WebRuntime/DashboardServer/static UI を統合。

## Acceptance matrix

| 領域 | 最低受入条件 |
|---|---|
| schema | dataclass JSON round-trip、unknown/placeholder Act 拒否 |
| config | deep merge、invalid interval/quiet hour/mode/tool/governance 拒否 |
| persistence | WAL schema、graph/urge/deed/receipt/identity/letter/vow/proposal/dream CRUD |
| Demesne | idempotent scaffold、sacred overwrite 拒否、tombstone/Loom append |
| runtime | metronome formula、resilient tick、context restore、pause/resume、restart |
| liveness | provider failure/garbled output でも user fallback、explicit no-reply のみ沈黙 |
| execution | disabled tool、risk gate、named CRITICAL approval、timeout 124 |
| gateway | chunk/strategy、Threshold、retry、dedup、identity challenge、queue fallback |
| provider | retry/fail-fast、secret masking、binding/proposal consent |
| surfaces | CLI JSON、CUI headless/approval、Web token/API/SSE/pause/header |

test module は common、memory、loom、metronome、core、executor、resilience、providers、gateway、sleep system、forge、bootstrap、cli、cui、web、surface、telegram bot に分けます。external provider/channel test は fake transport を使い credential/network に依存させません。

## Quality と smoke

```bash
python -m pytest -q
ruff check src tests
mypy src/vigil
python -m build
```

pytest-asyncio は `asyncio_mode=auto`、timeout は 120 秒です。manual smoke は次です。

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[tests]'
vigil env probe
vigil env setup --demesne /tmp/vigil-smoke
vigil run --dry --ticks 2 --demesne /tmp/vigil-smoke
vigil status --json --demesne /tmp/vigil-smoke
vigil web --demesne /tmp/vigil-smoke --no-browser
```

終了は Ctrl+C とし、`hearth/context.json`、`state.json`、Loom が残ることを確認します。VIGIL は local single-operator architecture です。Sandbox は OS isolation ではなく、Web token は public multi-user auth ではありません。production exposure には TLS/reverse proxy、real authz、process isolation、backup、rate limit、secret rotation を別途追加します。
