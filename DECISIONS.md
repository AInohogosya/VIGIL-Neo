# VIGIL Design Decisions

This file records the decisions that shape VIGIL. Each entry names the
decision, the alternatives considered, and the reason it was made.

## 0. Product identity

- **0.1 The product is named VIGIL, never with a version suffix.** Version
  numbers exist only in `pyproject.toml` and `src/vigil/__init__.py`.
- **0.2 Model governance is absolute.** VIGIL never auto-edits, retrains,
  tweaks, or switches its own models. Every model change requires explicit
  human consent through one of the named channels (`cli`, `cui`,
  `config_edit`, `proposal_approval`) and is audited.
- **0.3 One command must be enough.** The release surface is `vigil` first;
  everything else is refinement. First-run bootstrap is automatic for safe,
  user-scoped steps only; anything system-scoped or credential-touching
  requires explicit consent.

## 1. The Demesne (Sections 3, 4)

- **1.1 The filesystem is the body.** Long-term memory lives in files; the
  process table is musculature; the loom is the stream of consciousness; git
  history is the autobiography. This grounds the architecture in observable
  state rather than hidden databases.
- **1.2 Sacred directories are append-only.** `hearth/loom`, `hearth/amendments`,
  `hearth/scars` and `hearth/graveyard` are code-level append-only, with
  best-effort OS enforcement where available (chattr on Linux; code guard on
  macOS). Nothing is silently deleted; deaths are tombstones.
- **1.3 The default Demesne root is `~/.local/share/vigil`.** Explicit
  `--demesne` overrides always win over the config file, so a command-line
  target can never be silently clobbered by a stale `config.yaml`.

## 2. Bootstrap (Section 4)

- **2.1 Ten ordered steps, one consent model.** The plan is `s01…s10`; `--yes`
  auto-approves only LOW/MEDIUM user-scoped steps. `s05.keyring` and
  `s07.services` are mandatory-consent regardless of flags.
- **2.2 `vigil up` auto-applies only the safe subset.** Steps that are LOW
  risk, user-scoped, and touch no credentials or system services run without
  prompts on first start. Everything optional is reported as a hint, never
  silently skipped.
- **2.3 Every step leaves a receipt and a resume marker.** `hearth/.bootstrap_state`
  tracks progress so `vigil env repair` can finish interrupted setups; the
  marker is removed on completion.

## 3. Core loop (Sections 5, 6, 7)

- **3.1 The loop runs on its own metronome.** User input is a high-salience
  event fed through the sensorium, never the condition of existence.
- **3.2 Vitals are continuous, not boolean.** Drives decay exponentially
  toward bases; arousal, fatigue and sleep pressure integrate from them; mood
  is an EMA label. This is the interior state the cortex sees.
- **3.3 Restart continuity is authoritative.** `hearth/context.json` carries
  state, vitals, candidates and thread keys; a restarted process picks up
  exactly where the last run stopped, and the loom replays conversation.

## 4. Execution (Section 11)

- **4.1 Risk classes gate every act.** LOW/MEDIUM run under the sandbox;
  HIGH requires operator approval; CRITICAL requires a named-channel
  confirmation and has no unattended path.
- **4.2 Approvals in the CUI are real.** HIGH/CRITICAL acts surface in an
  approvals modal via a thread-safe bridge; the core loop waits, the operator
  decides, and the decision is recorded through the `cui` consent channel.

## 5. Gateway (Sections 19–28)

- **5.1 One normalized schema, many channels.** Telegram, Discord, WhatsApp,
  WeChat and the CUI all become `SensorEvent`s; replies leave through a
  delivery router with chunking and per-channel adapters.
- **5.2 Delivery degrades visibly, never silently.** Without Redis the queue
  runs in degraded in-memory mode with a clear warning and a documented
  recommendation to configure Redis.

## 6. Versioning

- **6.1 The 1.0.0 release consolidates the operator surface.** Prior to 1.0,
  startup required several distinct commands (`env setup`, `setup`, `run` or
  `cui`). Since 1.0, `vigil` alone bootstraps and starts; the rest of the CLI
  exists for explicit control.
