# VIGIL: The Agent as Implemented

**Scope:** the current local VIGIL worktree, not an aspirational product description  
**Evidence standard:** implementation, configuration contracts, and tests in this repository  
**Snapshot date:** 2026-08-20 (JST)

> **Bottom line:** VIGIL is a local, persistent, event-driven LLM agent runtime. It does not contain a continuously running, self-contained intelligence. Instead, it combines durable local state, an asynchronous event queue, a periodic scheduler, an injected LLM completion function, a governed action pipeline, and local audit records. The agent can only reason when a focus is selected and a configured provider can complete a request. It can only produce effects when policy, grants, approval rules, and the executor permit them.[1] [2]

This document deliberately prioritizes the **agent core**: perception, state, focus selection, reasoning, action authorization, execution, verification, and continuity. Interfaces such as the terminal UI, dashboard, and messaging channels are treated only as ways to inject events into or observe the same runtime.

## 1. What VIGIL Actually Is—and Is Not

VIGIL is a Python package named `vigil`, version `1.0.0`, requiring Python 3.11 or newer. Its executable entry point is `vigil = vigil.cli:main`. At runtime, the application builds one local cognitive runtime containing a Sensorium, Metronome, Vitals, Bazaar, Cortex, Executor, local storage, and the newer governed-agent layer. CUI, Web, and Telegram paths are adapters around this shared runtime rather than independent agents.[1] [3]

| Statement | Reality in the current implementation |
|---|---|
| Persistent agent | State, context, logs, and records are written to local files and SQLite so that a later process can restore part of its prior state. It does **not** guarantee a resident OS service, automatic restart, or uninterrupted operation.[3] |
| Autonomous agent | A periodic loop can process events and optional background triggers without a fresh user message. It does **not** guarantee useful self-directed work, task completion, or correct prioritization.[2] [4] |
| Governed agent | Normal runtime Acts are routed through Goal, Intent, Policy Decision, and Tool Run records before the legacy Executor is invoked. This is a local control path, not a formal proof of safety against a compromised host or bypassing caller.[5] [6] |
| Sandbox | Shell and file actions are guarded by pattern checks, workspace confinement, environment restriction, and timeout handling. It is **not** a container, VM, OS firewall, or network namespace.[7] |
| Memory | VIGIL has JSON/JSONL state and a SQLite memory store. It has no vector database, cloud synchronization, or durable distributed coordination by default.[8] |

The currently tested worktree passed `390` tests with `pytest -q` during this review. That result confirms regression coverage in the local test environment; it does not prove external provider availability, real channel delivery, safe production deployment, or agent quality.[16]

## 2. The Runtime Boundary

The runtime factory `_build_core_runtime()` is the practical answer to “what is the VIGIL agent?” It constructs the secret store, provider registry, SQLite-backed memory, Sensorium, Loom, Undercurrent, Creed, Metronome, Vitals, Bazaar, Cortex, Executor, GovernanceStore/GoalOrchestrator, DeliberationScheduler, and SleepPipeline. It then injects these into one `VigilCore` instance.[3]

```mermaid
flowchart LR
    S[Surfaces and channels] -->|normalized input| N[Sensorium]
    N --> Q[Async event queue]
    Q --> M[Metronome tick]
    M --> C[VigilCore]
    C --> B[Bazaar: choose Focus]
    B --> X[Cortex: LLM request and strict parse]
    X --> O[GoalOrchestrator]
    O --> P[PolicyEngine]
    P -->|allowed| E[Executor]
    E --> R[Receipt]
    R --> G[ToolRun / Artifact / Evaluation]
    C --> L[Loom JSONL]
    C --> D[(SQLite memory and governance store)]
    C --> A[Undercurrent / Sleep / Deliberation]
```

The shared runtime owns the agent’s in-memory state. It is intentionally not created at module import time. Consequently, importing VIGIL does not itself start a server, provider client, or autonomous loop. A command or surface must construct and run the runtime.[9]

The runtime also establishes several operational defaults that materially affect the agent’s behavior. `Cortex` receives no LLM callback in `--dry` mode, so it cannot obtain a model-generated Thought. In an interactive runtime, the metronome maximum interval is reduced to five seconds even when configuration permits a longer maximum, making user-facing turns more responsive. The default action workspace is the Demesne root unless `VIGIL_ACTION_WORKSPACE` overrides it.[3]

## 3. The Agent’s Durable Body: Demesne, Loom, and SQLite

VIGIL calls its user-controlled local state root the **Demesne**. The default path is `~/.local/share/vigil`. A Demesne is considered valid only when both `hearth/creed.md` and `memory/memory.db` exist; merely creating a directory does not establish a usable agent state.[9]

```text
<demesne>/
├── hearth/
│   ├── creed.md                 # rules text
│   ├── vitals.json              # Vitals snapshot
│   ├── state.json               # Core state
│   ├── context.json             # authoritative recovery bundle
│   ├── providers.json           # purpose → provider:model binding
│   ├── loom/                    # daily append-only JSONL records
│   ├── amendments/ scars/ graveyard/ grudges/ kiln/
└── memory/
    └── memory.db                # SQLite database
```

The files do not all serve the same purpose. `state.json` records the last tick, active obsession, tick count, and sleep timing. `vitals.json` records the Vitals model. `context.json` is the more important restart bundle: on restoration it overrides separately read state and vitals, and can include recent Focus candidates, up to sixteen context keys, and a recent Loom window. This is persistence of selected runtime data, not complete replay of every Python task, network request, or external side effect.[8] [9]

`Loom` is an append-only JSONL audit stream stored by UTC date. Entries include timestamps, kinds, content, context keys, phases, and metadata. The implementation treats `loom`, `amendments`, `scars`, and `graveyard` as sacred append-only paths. The code rejects ordinary overwrite, truncation, and delete attempts against them. On Linux it may attempt `chattr +a` on a best-effort basis; on macOS the protection is only the application-level guard. Therefore these paths support reviewability, but are not tamper-proof storage against another program, an administrator, or a compromised account.[8] [9]

SQLite is the authoritative store for structured records. It uses WAL mode, a five-second busy timeout, `synchronous=NORMAL`, foreign keys, and one internal lock to serialize database access. Existing schemas cover graph nodes and edges, beliefs, urges, deeds, receipts, identities, channel links, audit records, context sessions, letters, vows, model-change proposals, and dreams. The governed-agent layer adds durable data for goals, plans, capabilities, grants, action intents, decisions, tool runs, artifacts, evaluations, evidence links, proposals, jobs, preferences, and circuit-breaker state.[8] [5]

| Store | What it represents | What it does not represent |
|---|---|---|
| `Loom` | An append-oriented operational trace of what VIGIL recorded as events, thoughts, acts, sleep, and related phases. | A cryptographically immutable ledger or proof that an external effect occurred. |
| `MemoryStore` | Local graph memory, candidate work, receipts, identity links, delivery records, and operational state. | Semantic truth, a knowledge graph with provenance guarantees, or cloud-shared memory. |
| `GovernanceStore` | The causal chain around an Act: goal, plan, intent, decision, tool run, artifact, evaluation, and evidence. | A universal authorization system outside VIGIL’s own call path. |
| `SecretStore` | Provider/channel secrets in an OS keyring when available, otherwise an encrypted local vault. | Protection from an unsafe local account, compromised device, unsafe backups, or secret exfiltration by already-authorized code.[10] |

## 4. Perception: Sensorium and Context Separation

Every normal input is normalized into a `SensorEvent`. The event carries `source`, `channel`, `context_key`, timestamp, salience, optional payload, deduplication key, and event ID. Sensorium assigns timestamps and IDs, redacts payloads, applies deduplication where a key exists, then writes the event into an internal FIFO asynchronous queue and subscriber queues. It does not call an LLM and does not decide what action to take.[4] [8]

The `context_key` is the actual conversation isolation mechanism. A direct CLI session defaults to `cli:local:session_default`; threads and groups are intended to use distinct keys. Core tracks only the most recent sixteen context keys in its durable context bundle. This is enough to avoid mixing ordinary conversations in the common case, but it is not a broad multi-user isolation architecture: all state is still local to one Demesne and its operator.[9]

During each tick, Core drains Sensorium events in FIFO order, adds them to Loom, touches the context registry, and translates them into Focus candidates. A normal surface therefore does not directly “ask the LLM.” It contributes an event, which will be handled at the next eligible agent tick.[4] [11]

## 5. Timing and Internal State: Metronome and Vitals

Metronome is the scheduler that turns an event queue and state into repeated agent opportunities. Its interval is calculated as follows:

> `interval = min + (max - min) * (1 - clamp(arousal, 0, 1))`

With the default configuration, the interval range is two to sixty seconds. Higher arousal produces more frequent ticks. While paused, the scheduler waits briefly and creates no future ticks; pause does not cancel an already executing thought or action. In resilient mode, a handler exception is logged and the next beat remains possible, while cancellation is re-raised rather than swallowed.[4] [10]

Vitals is a numeric state model rather than an emotional or conscious system. It stores drives such as curiosity, craft, order, grudge, beauty, company, consequence, and understanding, together with mood, arousal, fatigue, sleep pressure, and obsession state. Events and time affect these numbers through feed, drift, and moving-average updates. The resulting values influence tick cadence and form part of the model prompt, but they do not establish an independently validated motivation system.[4] [9]

| Component | Concrete behavior | Important limit |
|---|---|---|
| Metronome | Generates a `Tick` from current arousal, pending event count, and obsession state. | No OS-level supervisor or automatic process restart exists. |
| Vitals | Maintains numeric signals, saves and restores them, and changes Core inputs. | Values are internal heuristics; they do not measure real-world mental state. |
| Pause | Stops future tick creation and queued-work consumption. | It does not retroactively cancel an in-flight action.[2] [4] |
| Stop | Waits for an active thought task for roughly two seconds, cancels it if still active, then persists state and context. | It cannot undo effects that an already-running external command or API call completed.[9] |

## 6. Attention and Work Selection: Bazaar, Focus, Urges, and Obsession

The agent does not run every queued idea immediately. It converts viable inputs into `Focus` candidates. A Focus includes an ID, title, salience, drive alignment, urgency, cost, source, payload, and optional deadline. Bazaar chooses the maximum bid unless a veto applies; an active obsession has priority. The documented obsession threshold is `0.90`.[4]

Sources of work include newly drained user events, open Urges in SQLite, due Vows, and optional background cognition. If there is no candidate, Core checkpoints state and returns without calling the Cortex. This is one of the key differences between an event-driven runtime and an always-thinking agent: a running VIGIL process can have ticks that do no model work at all.[4]

Core protects against duplicate concurrent work on the same focus. When a Focus is selected, it enters obsession, runs the thought/action process, records its outcome, exits obsession, and checkpoints. The system can retain a work item across restarts as state/context data, but that does not turn it into a fault-tolerant durable workflow engine for arbitrary external effects.[4] [8]

## 7. Reasoning: Cortex Is an LLM Adapter, Not an Unbounded Inner Mind

`Cortex` receives an injected asynchronous completion function. The regular runtime implements this by calling `ProviderRegistry.complete(purpose, prompt)`, normally under the `cortex` purpose binding. The prompt is assembled from the selected Focus, Vitals, redacted recent Loom records, related memory, enabled tools, permission information, conversation context, and outputs from prior tool rounds.[3] [4]

The expected model output is a JSON object with a textual observation, reasoning text, and an array of Acts.

```json
{
  "thought": "What I observed",
  "reasoning": "Why I selected the next step",
  "acts": [
    {
      "type": "read",
      "reason": "Inspect the current repository state",
      "params": {"path": "README.md"}
    }
  ]
}
```

Cortex accepts plain JSON or fenced JSON. It reconstructs and validates each Act rather than treating arbitrary model text as executable. Unknown action types, an empty reason, an empty shell command, incomplete edits, and placeholder code are rejected. Cortex can request correction up to the configured parse retry limit, which defaults to ten. If it still cannot obtain a valid structure, the result is a plain murmur rather than an action plan.[4] [8]

A tick can conduct up to eight continuation rounds. After a non-`speak` receipt, the relevant result fields are fed into the next prompt and template placeholders such as `{{tool_output}}` are recursively substituted. This gives the model limited observe–act–observe iteration. It does not grant unlimited recursive planning, an unbounded context window, or guaranteed convergence to a correct answer.[4]

If a user-originated Focus suffers provider or parsing failure and produces no reply, Core sends a fixed liveness fallback unless the user made a narrowly recognized explicit request for silence. The fallback improves observable responsiveness; it is not a recovery of the original reasoning task.[4] [11]

## 8. The Core Agent Loop

The practical agent loop is below. It separates perception, attention, model reasoning, governance, effects, and persistence. This separation matters because a model producing valid-looking text is not sufficient for VIGIL to produce an effect.

```mermaid
sequenceDiagram
    participant M as Metronome
    participant C as VigilCore
    participant S as Sensorium
    participant B as Bazaar
    participant X as Cortex
    participant O as GoalOrchestrator
    participant P as PolicyEngine
    participant E as Executor
    participant D as Loom / SQLite

    M->>C: Tick
    C->>S: drain events
    S-->>C: SensorEvent[]
    C->>D: record event and context
    C->>B: select Focus
    B-->>C: Focus or none
    alt Focus exists
        C->>X: prompt(Focus, Vitals, memory, Loom, tool results)
        X-->>C: Thought + validated Acts
        loop each Act / continuation round
            C->>O: prepare and execute Act
            O->>D: Goal, Plan, Intent
            O->>P: authorize Intent
            P->>D: PolicyDecision
            alt allowed
                O->>E: execute legacy Act
                E->>D: Receipt
                O->>D: ToolRun, Artifact, Evaluation, Evidence
            else held or denied
                O->>D: retained decision and reason
            end
        end
        C->>D: checkpoint and exit obsession
    else No candidate
        C->>D: checkpoint only
    end
```

The loop’s key failure behavior is also explicit. Handler-level exceptions become synthetic failure receipts where possible, and the Core attempts to continue remaining Acts. This protects the loop from a single ordinary tool failure, but there is no claim that every partially completed multi-step task can be consistently recovered or rolled back.[4] [7]

## 9. Governed Agent Layer: Goal → Plan → Intent → Decision → Tool Run

The current worktree places `GoalOrchestrator` between `VigilCore` and the legacy `Executor`. This is the most important change to understand when focusing on the agent itself. A selected Focus is associated with a Goal Session. A legacy Act becomes a durable `ActionIntent` and a single-node Plan. The Policy Engine evaluates the Intent before the Executor can perform the corresponding legacy action.[3] [5]

| Record | Role in the implemented agent |
|---|---|
| Goal Session | Correlates a Focus with an active, paused, completed, or failed unit of work. It is not a general human-level long-term-goal system.[5] [12] |
| World State | Holds structured hypotheses, risks, and open questions associated with the Goal. |
| Plan / Plan Node | Persists the planned step structure; the direct Act bridge creates a single-node plan for an Act. |
| Capability Manifest | Describes a bounded capability and its constraints. |
| Action Intent | The durable, structured representation of an intended effect, with an idempotency key. |
| Delegation Grant | Scope-limited authority checked against the Intent. |
| Policy Decision | A durable allow, hold, or deny decision with reason codes. |
| Tool Run | The record of a permitted executor attempt; it is reused to prevent duplicate execution of the same Intent. |
| Artifact, Evaluation, Evidence Link | Records outputs, checks, and the evidence chain after the executor result. |

`GoalOrchestrator.ensure_goal()` creates or resumes a Goal and seeds world-state/evidence records. `prepare_act()` converts the legacy Act to a persisted Intent and plan. `execute_act()` first requests a policy decision; only an allowed Intent goes to the Executor. After execution, it records Tool Run data, artifacts, evaluations, and evidence links. It can reuse an existing Tool Run for the same idempotent Intent rather than attempting the effect twice.[5]

The implementation automatically ensures built-in grants only for `remember`, `schedule`, `sleep`, `speak`, and `draft_letter`. This is deliberately narrower than allowing every action in the basic tool set. Shell commands, edits, Git actions, and task cancellation therefore do not become automatically autonomous merely because a model proposed them.[5]

### 9.1 Policy decision inputs

`PolicyEngine` is deterministic code, not an LLM judge. It evaluates the Goal status, circuit-breaker state, Intent expiration, capability validity, budget, evidence sufficiency, communication mode, grant scope, and approval requirement. Each resulting decision is persisted.[6]

| Decision input | Effect in the current implementation |
|---|---|
| Goal state | Paused or completed Goals are blocked from new execution. |
| Circuit breaker | An active breaker can halt even read operations. |
| Expiry and capability | Expired or capability-invalid Intents do not proceed. |
| Evidence | Unresolved evidence blocks non-read effects. Hypothesis-only evidence blocks publish or irreversible effects. |
| Communication mode | `silent` denies agent-originated message effects before a Tool Run is created. |
| Grant | Missing, expired, or scope-mismatched grants produce hold or deny outcomes. |
| Approval | Actions requiring approval remain held until the necessary authorization exists.[6] |

Preferences are controlled as user/settings-owned data. Model-generated changes to preference memory are rejected. Improvement proposals, including those affecting policy or grant behavior, are not auto-applied; the foundation requires human approval for them. This is a real control mechanism in the agent layer, but it does not guarantee that every legacy or external path in a wider application has been made incapable of bypassing it.[6]

## 10. The Legacy Executor Remains the Final Effect Boundary

Even after the governed layer allows an Intent, the legacy `Executor` applies its own controls. It derives risk, creates a Receipt, checks whether the tool is enabled, validates shell inputs before approval, requests approval for high-risk operations, executes a type-specific handler, redacts and truncates result text, and persists a Receipt even when an exception occurs.[7]

| Act type | Default risk | Implemented effect |
|---|---:|---|
| `read`, `remember`, `schedule` | LOW | Read a workspace file; create a local memory node; create a Vow/scheduled record.[7] |
| `speak`, `draft_letter`, `spawn_savant`, `spawn_deed`, `sleep` | Usually MEDIUM | Send through an injected sink, stage a letter, create injected work, or invoke registered cognitive hooks. Without a sink, `speak` is receipt-only.[7] |
| `shell`, `edit`, `git` | HIGH | Run a shell command, apply a patch/replacement, or use a restricted Git command set.[7] |
| `kill` | CRITICAL | Cancel and await a VIGIL-registered background task. It is not a general arbitrary-process killer.[7] |

Risk can escalate based on parameters. References to Creed, provider configuration, config files, keyrings, `--force`, `hard reset`, or `--hard` can make an action CRITICAL. A standard PolicyGate requires an approval callback for HIGH risk. CRITICAL requires approval plus a non-empty named channel. Without callbacks, the outcome is deny. This means the normal runtime does not silently grant high-risk execution just because the model emitted an Act.[7]

A successful MEDIUM-risk action may trigger a best-effort Git auto-commit using `git add -A` and a redacted commit message. A failed auto-commit does not convert the original successful action into a failure. Operators must understand this behavior if their workspace is a Git repository.[7]

### 10.1 Sandbox limits, stated precisely

The sandbox uses `asyncio.create_subprocess_shell`. By default, it checks the resolved working directory against the workspace, rejects destructive command patterns, rejects command chaining markers including `;`, `&&`, `||`, backticks, and `$()`, sets a thirty-second timeout, and restricts the environment to a whitelist plus explicit extras. It also sets `VIGIL_SANDBOX_NETWORK_DENIED=1` and `NO_PROXY=*`.[7]

Those environment variables do **not** enforce OS-level network denial. There is no container, virtual machine, mandatory access control policy, firewall setup, or network namespace. The sandbox is therefore a guardrail for cooperative and ordinary accidental misuse, not a safe execution environment for hostile commands or untrusted code.[7] [2]

File edits are constrained by resolving the target and all diff paths under the workspace. The editor accepts unified diffs or one replacement anchor. This reduces accidental path escape, but it does not create an adversarially secure filesystem boundary against every symlink, race, privilege, or host-compromise scenario.[7]

## 11. Memory, Learning, and Recovery Are Deliberately Limited

The agent can create graph nodes, edges, beliefs, Urges, Deeds, Receipts, Vows, proposals, dreams, and governance records. It also maintains conversation history by reconstructing a transcript from Loom records for each context key. This provides local continuity across sessions and supplies material to later prompts.[8] [11]

However, VIGIL does not automatically train or tune a model, automatically switch model providers, or automatically apply improvement proposals. Configuration load explicitly refuses `governance.allow_auto_model_switching=true` and `governance.allow_auto_tuning=true`. Provider/model binding changes require an operator consent channel such as CLI, config edit, CUI, Web, or bootstrap.[10]

The agent’s “memory” should therefore be understood as persisted structured context and local retrieval records. It is not self-modifying weights, an independently learned world model with verified truth, or an autonomous capability-acquisition system.[8] [10]

## 12. Background Cognition: What Runs Without a User Message

When `autonomy_enabled` is true, `_run_core_runtime()` starts Undercurrent and DeliberationScheduler alongside the Core loop. When it is false, neither background task starts. Their tasks are cancelled when the runtime ends.[3]

| Subsystem | Actual mechanism | Boundary |
|---|---|---|
| Undercurrent | Produces Urges from random walks, anomaly checks, Grudge data, and bisociation probes, then emits them into Sensorium.[4] | It creates candidates for Core; it does not guarantee productive insight. |
| SleepPipeline | Runs settling, sifting, consolidation, REM, and waking stages; can write dream/sleep records and continues later stages after some stage failures.[4] | It is a local data-processing pipeline, not biological sleep or a guarantee of memory improvement. |
| Gardener / Grudges | Handles kiln artifact promotion, tombstones, root-cause artifacts, regression-test references, and lessons.[4] | It does not reliably repair a repository or prevent future regressions. |
| Savant / Forge | Supports specialist subprocess and Git-worktree-oriented mechanisms where injected components permit them.[4] | It does not grant unrestricted code execution or autonomous deployment. |
| Deliberation | Stores user-owned topics and cadence in SQLite, reinjects due topics as low-salience Sensorium events, and uses recent user-visible reports as context.[13] | It does not store or expose private chain-of-thought, and it does not notify when no user-visible update is justified. |

Deliberation is sometimes easy to misread as “the agent continuously thinks in the background.” The actual mechanism is narrower: a durable scheduler polls due user-created sessions and injects a normal internal event into the same Core loop. It reschedules work after emission and respects pause, cancellation, duplicate prevention, and update rate limits. It is not a separate hidden reasoning process.[13]

## 13. Provider Dependency and Model Boundaries

Cortex is only as available as its purpose binding, endpoint, model identifier, network path, and secret. The provider registry contains HTTP completion paths for OpenAI, Anthropic, Mistral, Ollama, NIM, and OpenRouter. It applies a thirty-second completion timeout and retry logic for selected network and server failures; repeated timeout behavior is deliberately bounded. A configured default such as `openai:gpt-4o` does not include a usable key or guarantee that the provider still accepts that model.[10]

All model outputs are still untrusted suggestions from the perspective of the agent runtime. The parser validates structure. Policy and Executor decide whether a proposed action may create an effect. The raw model output should never be treated as an authorization, a grant, evidence of external truth, or an executable command.[4] [6] [7]

## 14. Minimal Role of Interfaces and Channels

CUI, localhost Web, CLI, Telegram, and webhooks matter because they supply inputs and receive outputs, but they are not the agent’s core intelligence. Their shared role is to normalize a message into a `SensorEvent`, subscribe to state/transcript updates, present approval requests, or attach a `speak` sink.[3] [14]

The local Web dashboard defaults to `127.0.0.1:8787` and creates a per-start capability token. The token protects mutating `/api/*` routes, but the dashboard is not a public multi-user authentication service. Webhook receiver code performs channel-specific validation and deduplication but does not provide TLS termination, public ingress, a tunnel, or reverse proxy. Those deployment concerns remain outside the agent runtime.[14] [15]

## 15. Operational Truths That Must Not Be Overstated

| Tempting claim | What the code actually supports |
|---|---|
| “VIGIL always thinks.” | It thinks only when a tick selects a Focus and the configured LLM call succeeds. Empty candidate sets produce a checkpoint without an LLM request.[4] |
| “VIGIL remembers everything.” | It persists selected JSON/JSONL/SQLite state, with bounded context keys and Loom windows. It does not guarantee complete, lossless reconstruction of runtime or external history.[8] [9] |
| “VIGIL safely executes whatever it plans.” | It has policy, grants, approval, workspace checks, and receipts, but its shell guard is not a security sandbox and host compromise remains outside its boundary.[6] [7] |
| “VIGIL is self-improving.” | It can store Urges, observations, proposals, and some artifacts. Automatic model switching, tuning, and autonomous application of improvement proposals are refused or gated.[6] [10] |
| “VIGIL is an always-on background agent.” | The process must be kept running by the operator or external service management. The repository does not guarantee a daemon supervisor or restart policy.[2] [3] |
| “VIGIL reliably completes external work.” | Provider calls, tools, message delivery, and external platforms may fail; receipts and retries record/manage some failures but do not turn them into completed work.[7] [15] |

## 16. Final Assessment

The implemented VIGIL agent is best described as a **governed local execution loop around an LLM**. Its important architectural strength is not that it claims an unconstrained autonomous mind, but that it separates: event intake, state, attention, LLM proposal, persisted intent, deterministic authorization, controlled execution, receipts, and restart context.

The architecture has meaningful local controls. Raw model output is parsed instead of executed; normal Acts pass through Goal/Intent/Policy before Executor; high-risk actions require approval; silent mode prevents agent-originated messages; tool results are recorded; and model switching or tuning is not self-authorized. These mechanisms make the agent inspectable and constrain effects within the implementation’s control path.[4] [5] [6] [7]

Its boundaries are equally important. VIGIL does not provide a container-grade sandbox, a process supervisor, a distributed workflow system, guaranteed provider availability, cryptographically immutable audit data, public deployment infrastructure, or a guarantee that its selected actions are correct or complete. It is a local agent runtime with durable state and layered guardrails—not an independently reliable digital worker or a complete security boundary.[2] [7] [15]

## References

[1]: pyproject.toml "Package metadata, dependencies, and console entry point"
[2]: docs/architecture.md "Implementation structure and explicit limits"
[3]: src/vigil/cli.py "Shared runtime construction and autonomous-task startup"
[4]: docs/rebuild/04-cognitive-runtime.md "Sensorium, Metronome, Cortex, Core, and background cognition"
[5]: src/vigil/agent/orchestrator.py "GoalOrchestrator: Intent preparation, policy-gated execution, verification"
[6]: src/vigil/agent/policy.py "PolicyEngine: deterministic action authorization"
[7]: docs/rebuild/05-execution-and-safety.md "Executor, approval, risk, and sandbox constraints"
[8]: docs/rebuild/02-data-and-persistence.md "Schemas, SQLite, Loom, and context persistence"
[9]: docs/rebuild/01-system-contract.md "Demesne, append-only paths, and runtime ownership"
[10]: docs/rebuild/03-configuration-bootstrap-providers.md "Configuration, secrets, providers, and governance"
[11]: src/vigil/core/core.py "VigilCore lifecycle, ticks, fallback behavior, and runtime integration"
[12]: docs/v3-governed-agent-foundation.md "Governed-agent foundation scope and migration boundary"
[13]: src/vigil/deliberation/service.py "Durable deliberation scheduler"
[14]: docs/rebuild/07-surfaces-cli-cui-web.md "Surface contract and localhost dashboard"
[15]: docs/rebuild/06-gateway-and-channels.md "Gateway, delivery, and webhook limits"
[16]: tests/ "Local test suite; 390 tests passed during this review"
