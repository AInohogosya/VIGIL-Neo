"""Common-layer tests: context keys, redaction, governance, schemas, clock."""

from __future__ import annotations

from pathlib import Path

import pytest

from vigil.common.contextkey import build, parse
from vigil.common.errors import ConfigRefusedError, ContextKeyError
from vigil.common.redact import MIN_SECRET_LENGTH, redact, redactor  # noqa: F401
from vigil.common.schema import LOOM_KINDS, Act, validate_act


class TestContextKey:
    def test_parse_roundtrip(self):
        key = build(channel="telegram", scope="user", identifier="abc-123")
        parts = parse(str(key))
        assert parts.channel == "telegram"
        assert parts.scope == "user"
        assert parts.identifier == "abc-123"

    def test_discord_thread_sub_channel(self):
        key = "discord:guild:987654:thread:445566:channel:112233"
        parts = parse(key)
        assert parts.channel == "discord"
        assert parts.thread == "445566"
        assert parts.sub_channel == "112233"

    def test_discord_plain_channel_no_sub(self):
        parts = parse("discord:user:112233")
        assert parts.channel == "discord"
        assert parts.identifier == "112233"
        assert parts.thread is None
        assert parts.sub_channel is None

    def test_invalid_key_rejected(self):
        with pytest.raises(ContextKeyError):
            parse("not-a-valid-key!!")

    def test_channel_extraction(self):
        assert parse("cli:local:session_default").channel == "cli"
        assert parse("cli:local:session_default").scope == "local"


class TestRedaction:
    def test_openai_pattern(self):
        assert "[REDACTED]" in redact("key is sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")

    def test_registered_secret_masked(self):
        secret = "s3cret-value-9x9x9x9x"
        redactor().register_secret(secret)
        assert redact(f"leak {secret} here") == "leak [REDACTED] here"

    def test_short_values_ignored(self):
        redactor().register_secret("ok")
        assert redact("smoke test begin") == "smoke test begin"

    def test_trim_variants_masked(self):
        secret = "my-long-probe-secret"
        redactor().register_secret(secret)
        out = redact(f"xx{secret}yy")
        assert "[REDACTED]" in out and "my-long-probe-secret" not in out


class TestConfigGovernance:
    def test_legacy_auto_model_switching_maps_to_provider_mode(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        path.write_text("governance:\n  allow_auto_model_switching: true\n", encoding="utf-8")
        loaded = Config.load(path)
        assert loaded.model_switching_enabled is True

    def test_config_refuses_auto_tuning(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        path.write_text("governance:\n  allow_auto_tuning: true\n", encoding="utf-8")
        with pytest.raises(ConfigRefusedError):
            Config.load(path)

    def test_defaults_are_governance_safe(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        Config().save(path)
        loaded = Config.load(path)
        assert loaded.model_switching_enabled is False


class TestConfigTools:
    def test_all_tools_enabled_by_default(self):
        from vigil.common.config import Config
        from vigil.common.schema import ACT_TYPES
        from vigil.executor.tools import tool_catalog

        cfg = Config()
        assert cfg.tools_enabled() == set(ACT_TYPES)
        assert {item["type"] for item in tool_catalog()} == set(ACT_TYPES)

    def test_tools_enabled_round_trip(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        Config().save(path)
        loaded = Config.load(path)
        loaded.set_tools_enabled(["shell", "edit", "speak"])
        assert loaded.tools_enabled() == {"shell", "edit", "speak"}
        loaded.save(path)
        reloaded = Config.load(path)
        assert reloaded.tools_enabled() == {"shell", "edit", "speak"}

    def test_unknown_tool_names_refused_at_load(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        path.write_text("tools:\n  enabled:\n    - shell\n    - not_a_tool\n", encoding="utf-8")
        with pytest.raises(ConfigRefusedError):
            Config.load(path)

    def test_unknown_tool_names_dropped_by_normalize(self):
        from vigil.executor.tools import normalize_tools

        assert normalize_tools(["shell", "bogus"]) == {"shell"}

    def test_tools_must_be_a_mapping(self, tmp_path: Path):
        from vigil.common.config import Config

        path = tmp_path / "config.yaml"
        path.write_text("tools: nope\n", encoding="utf-8")
        with pytest.raises(ConfigRefusedError):
            Config.load(path)


class TestSchemas:
    def test_act_requires_reason(self):
        with pytest.raises(ValueError):
            validate_act(Act(type="read", reason=""))

    def test_act_rejects_unknown_type(self):
        with pytest.raises(ValueError):
            validate_act(Act(type="explode", reason="why not"))

    def test_valid_act_passes(self):
        validate_act(Act(type="read", reason="to verify"))

    def test_structured_python_replacement_passes(self):
        validate_act(
            Act(
                type="edit",
                reason="add the missing exported constant",
                params={"path": "config.py", "patch": {"old": "CONFIG = {", "new": "PROMPT = '>'\n\nCONFIG = {"}},
            )
        )

    def test_loom_kinds_normative(self):
        assert "thought" in LOOM_KINDS
        assert "murmur" in LOOM_KINDS
        assert "tombstone" in LOOM_KINDS


class TestClock:
    def test_iso_has_utc_zone(self):
        from vigil.common.clock import DEFAULT_CLOCK

        iso = DEFAULT_CLOCK.iso()
        assert iso.endswith("Z") or "+" in iso[-6:]
