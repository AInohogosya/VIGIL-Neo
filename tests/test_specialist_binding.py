from __future__ import annotations

from vigil.common.config import Config
from vigil.providers.registry import ProviderRegistry


class _Secrets:
    def get(self, _: str) -> str | None:
        return None

    def set(self, _: str, __: str) -> None:
        pass

    def is_fallback(self) -> bool:
        return False


def test_specialists_purpose_uses_cortex_binding_when_not_explicitly_configured(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    registry = ProviderRegistry(config=cfg, secrets=_Secrets())
    registry.bind(
        purpose="cortex",
        provider="nim",
        model_id="openai/gpt-oss-120b",
        consent_channel="cli",
    )

    assert registry.purpose_binding("specialists") == "nim:openai/gpt-oss-120b"
