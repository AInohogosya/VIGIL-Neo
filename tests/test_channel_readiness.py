from __future__ import annotations

from vigil.common.config import Config
from vigil.gateway.readiness import channel_readiness


class Secrets:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get(self, key: str) -> str | None:
        return self.values.get(key)


def test_incomplete_channel_is_not_active_without_allowlist():
    status = channel_readiness(Config(), Secrets({"telegram:api_key": "token"}))
    assert status["telegram"]["configured"] is True
    assert status["telegram"]["active"] is False
    assert status["telegram"]["missing"] == ("allowlist",)


def test_complete_channel_is_active_with_required_secrets_and_allowlist():
    cfg = Config()
    cfg.data["discord"] = {"allowed_channels": "1001,1002"}
    status = channel_readiness(cfg, Secrets({"discord:api_key": "token"}))
    assert status["discord"]["active"] is True
    assert status["discord"]["allowed"] == {"1001", "1002"}


def test_wechat_requires_outbound_access_token_for_full_duplex():
    cfg = Config()
    cfg.data["wechat"] = {"allowed_users": "openid"}
    secrets = Secrets(
        {
            "wechat:api_key": "callback-token",
            "wechat:aes_key_b64": "43-character-key",
            "wechat:app_id": "appid",
        }
    )
    status = channel_readiness(cfg, secrets)
    assert status["wechat"]["active"] is False
    assert status["wechat"]["missing"] == ("wechat:access_token",)
