"""CLI surface tests (Section 30) — non-network, non-destructive only."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from vigil import __version__
from vigil.bootstrap.plan import MANDATORY_CONSENT
from vigil.cli import AUTO_SETUP_STEP_IDS, _config, _language_from_locale, app
from vigil.common.demesne import demesne_exists

runner = CliRunner()


def test_dashboard_language_maps_only_supported_os_languages():
    assert _language_from_locale("en_US.UTF-8") == "en"
    assert _language_from_locale("ja_JP") == "ja"
    assert _language_from_locale("zh-Hant-TW") == "zh"
    assert _language_from_locale("ko_KR") == "en"
    assert _language_from_locale("zha") == "en"




def test_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "VIGIL" in result.stdout
    assert __version__ in result.stdout


def test_version_flag():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "VIGIL" in result.stdout
    assert __version__ in result.stdout


def test_env_plan_json():
    result = runner.invoke(app, ["env", "plan", "--json"])
    assert result.exit_code == 0
    steps = json.loads(result.stdout)
    assert len(steps) == 11
    assert steps[0]["id"] == "s01.python_env"


def test_env_status_json(tmp_path):
    result = runner.invoke(app, ["env", "status", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert "demesne" in payload


def test_teardown_aborts_without_confirmation(tmp_path):
    (tmp_path / "hearth").mkdir()
    (tmp_path / "memory").mkdir()
    (tmp_path / "hearth" / "creed.md").write_text("# creed\n", encoding="utf-8")
    (tmp_path / "memory" / "memory.db").touch()
    result = runner.invoke(app, ["env", "teardown", "--demesne", str(tmp_path)], input="\n")
    assert "DESTRUCTIVE" in result.stdout
    assert result.exit_code == 1
    assert demesne_exists(tmp_path)


class TestConfigDemesneOverride:
    """An explicit --demesne must always win over a config file's root."""

    def test_explicit_root_beats_config(self, tmp_path):
        root = tmp_path / "alt"
        (root / "hearth").mkdir(parents=True)
        (root / "hearth" / "config.yaml").write_text(
            "demesne_root: /somewhere/else\n", encoding="utf-8"
        )
        cfg = _config(str(root))
        assert cfg.demesne_root == root


class TestAutoSetupSelection:
    def test_safe_steps_only(self):
        assert {
            "s01.python_env",
            "s02.dependencies",
            "s03.dem_scaffold",
            "s06.config",
            "s06b.local_model",
            "s09.smoke",
            "s10.report",
        } == AUTO_SETUP_STEP_IDS

    def test_no_mandatory_consent_steps(self):
        assert AUTO_SETUP_STEP_IDS.isdisjoint(MANDATORY_CONSENT)

    def test_no_system_or_high_risk_steps(self):
        from vigil.bootstrap.plan import probe_plan
        from vigil.common.config import Config

        for step in probe_plan(Config()):
            if step.id in AUTO_SETUP_STEP_IDS:
                assert step.scope == "user"
                assert step.risk_class in ("LOW", "MEDIUM")


class TestDoctor:
    def test_missing_demesne_reports_failure(self, tmp_path):
        result = runner.invoke(app, ["doctor", "--demesne", str(tmp_path / "none")])
        assert result.exit_code == 1
        assert "doctor" in result.stdout

    def test_doctor_json_shape(self, tmp_path):
        result = runner.invoke(app, ["doctor", "--json", "--demesne", str(tmp_path / "none")])
        assert result.exit_code == 1
        checks = json.loads(result.stdout)
        assert isinstance(checks, list)
        assert all("ok" in c and "title" in c for c in checks)


class TestStatus:
    def test_status_missing_demesne(self, tmp_path):
        result = runner.invoke(app, ["status", "--demesne", str(tmp_path / "none")])
        assert result.exit_code == 0
        assert "present:" in result.stdout

    def test_status_json(self, tmp_path):
        result = runner.invoke(app, ["status", "--json", "--demesne", str(tmp_path / "none")])
        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["present"] is False
        assert "bootstrap_stage" in payload


class TestUp:
    def test_up_missing_demesne_skips_bootstrap_with_flag(self, tmp_path):
        """--skip-setup must not fabricate a demesne; it should refuse cleanly."""
        result = runner.invoke(
            app, ["up", "--skip-setup", "--demesne", str(tmp_path / "none")]
        )
        assert result.exit_code != 0
        assert "no demesne" in result.stdout

def test_env_status_accepts_explicit_demesne(tmp_path):
    result = runner.invoke(app, ["env", "status", "--demesne", str(tmp_path), "--json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["demesne"] == str(tmp_path)


def test_run_rejects_invalid_negative_ticks(tmp_path):
    result = runner.invoke(app, ["run", "--ticks", "-2", "--demesne", str(tmp_path)])
    assert result.exit_code == 2
    assert "non-negative" in result.output
