# Changelog

All notable changes to VIGIL are documented in this file. The project follows the principles of [Keep a Changelog][1] and [Semantic Versioning][2].

## [Unreleased]

### Changed

- Delegated Flamingo runs now show the Chromium window by default so operators can watch the browser work (`--headed` is passed explicitly for both `run` and `observe`). Set `VIGIL_FLAMINGO_HEADLESS=1` (true/yes/on) to hide it again; the adapter's flag overrides any `browser.headless` value in the delegated config files.
- Specialist catalog questions ("サブエージェントは何個ある？" etc.) are no longer intercepted by a deterministic host-side registry reply on any surface (CUI, web chat). Cortex now answers them conversationally from the specialist definitions embedded in the delegation prompt; the FACTUAL SPECIALIST INVENTORY RULE still forbids inventing aliases or identities. The runtime registry remains the single source of truth for delegation policy, approvals, and the specialists web console.

### Added

- Web dashboard image upload: the chat composer accepts up to 4 inline images (png/jpeg/webp/gif, ≤5 MB each) via the attach button or clipboard paste. Images are stored in the Demesne (`hearth/web_uploads/`) and delivered to the bound model as native multimodal content (OpenAI image parts, Anthropic base64 blocks, Ollama `images`). Upload is capability-gated: `/api/status` reports whether the current cortex model supports vision (`supports_vision`), and both the UI (disabled attach button) and the provider layer refuse images for text-only models.
- Flamingo is now a registered VIGIL specialist sub-agent (`flamingo` domain): bounded browser operation delegated through the local `Flamingo/browser-agent` runtime with its own policy engine (domain rules, non-interactive approval denial) and run receipts. Task types: `observe`, `extract`, `run_task` (review required).
- Human-gate relay: Flamingo records unanswered `ask_human` questions in its final report, VIGIL receipts carry a structured `user_action_required` / `user_action_instructions` block (sign-in walls, CAPTCHAs, 2FA), and the Cortex delegation contract requires relaying those steps verbatim as user-only actions.

### Fixed

- Delegated browser research no longer dies with `No progress` after three identical scroll steps. The adapter read only `input.url` while the Cortex contract also allows `input.start_url`, so tasks like "Wikipediaで「りんご」を調べて" reached Flamingo without any URL; the default heuristic planner then looped on `about:blank`. The adapter now accepts both keys, launches Flamingo with its remote-LLM planner config (`VIGIL_FLAMINGO_CONFIG` override, bundled `config/openrouter.yaml`, else `--planner remote_llm` when an API key exists), and detaches stdin so interactive prompts can never hang invisibly on the server's terminal.
- Site restrictions lifted: Flamingo's domain policy is unrestricted by default (`config/policy.yaml`: `default: allow`) and all "strict allowlist" messaging in the registry, delegation prompt, prompts, and user-facing warnings was updated to match; denylist entries, CAPTCHA-evasion denial, and credential-entry protection remain in force.

## 1.0.0 - 2026-08-15

### Added

- Public-release baseline for ;s persistent cognitive architecture and one-command startup surface.VIGIL
- Terminal CUI, local web surface, headless runtime, and normalized messaging-gateway interfaces.
- Provider onboarding, explicit model-governance controls, persistent local Demesne state, operator documentation, deployment examples, and automated tests.

### Security

- Explicit approval flows for high- and critical-risk actions.
- Local credential-handling and redaction support within the application architecture.

### Notes

Version `1.0.0` establishes the first public changelog baseline. Earlier repository history may contain development milestones that are not retroactively represented as release notes.

## References

[1]: https://keepachangelog.com/en/1.1.0/ "Keep a Changelog"
[2]: https://semver.org/spec/v2.0.0.html "Semantic Versioning 2.0.0"

[Unreleased]: https://github.com/AInohogosya/VIGIL/compare/alpha-7...HEAD
[1.0.0]: https://github.com/AInohogosya/VIGIL/releases/tag/v1.0.0
