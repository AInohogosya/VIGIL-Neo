"""WeChat Official Account adapter (Section 17).

- signature verification (SHA1 of sorted params + token)
- AES-256-CBC payload decryption (PKCS7), encrypted replies
- immediate idempotent responses, strict deduplication by MsgId
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from typing import Any

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from defusedxml import ElementTree as ET

from vigil.common.log import get_logger
from vigil.gateway.adapters import Adapter, OutboundPayload

log = get_logger("gateway.wechat")


def decrypt_aes(ciphertext_b64: str, aes_key_b64: str, expected_app_id: str | None = None) -> str:
    """Decrypt an official-account callback payload (AES-256-CBC, PKCS7)."""
    key = (
        base64.b64decode(aes_key_b64 + "=")
        if len(aes_key_b64) % 4
        else base64.b64decode(aes_key_b64)
    )
    iv = key[:16]
    raw = base64.b64decode(ciphertext_b64)
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    dec = cipher.decryptor()
    padded = dec.update(raw) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    plain = unpadder.update(padded) + unpadder.finalize()
    if len(plain) < 20:
        raise ValueError("invalid WeChat payload")
    msg_len = int.from_bytes(plain[16:20], "big")
    end = 20 + msg_len
    if end > len(plain):
        raise ValueError("invalid WeChat message length")
    app_id = plain[end:].decode("utf-8")
    if expected_app_id is not None and not hmac.compare_digest(app_id, expected_app_id):
        raise ValueError("WeChat AppID mismatch")
    return plain[20:end].decode("utf-8")


def encrypt_aes(plaintext: str, aes_key_b64: str, app_id: str) -> str:
    key = (
        base64.b64decode(aes_key_b64 + "=")
        if len(aes_key_b64) % 4
        else base64.b64decode(aes_key_b64)
    )
    body = plaintext.encode()
    payload = os.urandom(16) + len(body).to_bytes(4, "big") + body + app_id.encode()
    padder = padding.PKCS7(128).padder()
    padded = padder.update(payload) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(key[:16]))
    enc = cipher.encryptor()
    return base64.b64encode(enc.update(padded) + enc.finalize()).decode()


class WeChatAdapter(Adapter):
    channel = "wechat"

    def __init__(self, *, token: str, aes_key_b64: str, app_id: str, access_token: str | None = None, client: Any = None) -> None:
        super().__init__(client)
        self.token = token
        self.aes_key = aes_key_b64
        self.app_id = app_id
        self.access_token = access_token or ""
        self._client = client or httpx.AsyncClient(base_url="https://api.weixin.qq.com", timeout=30.0)
        self._seen: dict[str, str] = {}  # inbound MsgId -> last reply
        self._sent: dict[str, str] = {}

    def verify_signature(
        self, *, signature: str, timestamp: str, nonce: str, echo: str | None = None
    ) -> bool:
        parts = sorted([self.token, timestamp, nonce])
        digest = hashlib.sha1("".join(parts).encode()).hexdigest()  # noqa: S324 - required by WeChat protocol
        return hmac.compare_digest(digest, signature)

    def echo_plaintext(self, echo: str) -> str:
        res = "".join(sorted([self.token, echo]))
        digest = hashlib.sha1(res.encode()).hexdigest()  # noqa: S324 - required by WeChat protocol
        return digest

    def parse_callback(self, body: bytes, *, encrypted: bool = True) -> tuple[str, dict[str, Any]]:
        """Decrypt and parse the developer callback. Returns (msg_id, parsed)."""
        if encrypted:
            xml_root = ET.fromstring(body)
            encrypted_b64 = xml_root.findtext("Encrypt")
            if encrypted_b64 is None:
                raise ValueError("expected an encrypted callback (Encrypt node)")
            plain = decrypt_aes(encrypted_b64, self.aes_key, self.app_id)
            root = ET.fromstring(plain)
        else:
            root = ET.fromstring(body.decode("utf-8"))
        parsed: dict[str, Any] = {}
        for child in root:
            parsed[child.tag] = child.text or ""
        msg_id = parsed.get("MsgId") or parsed.get("CreateTime", "")
        return msg_id, parsed

    def reply_payload(
        self, to_user: str, from_user: str, text: str, *, encrypt: bool = True
    ) -> str:
        """Build the explicit, idempotent XML reply (encrypted by default)."""
        now = int(time.time())
        safe_text = text.replace("]]>", "]]]]><![CDATA[>")
        reply = (
            f"<xml><ToUserName><![CDATA[{from_user}]]></ToUserName>"
            f"<FromUserName><![CDATA[{to_user}]]></FromUserName>"
            f"<CreateTime>{now}</CreateTime><MsgType><![CDATA[text]]></MsgType>"
            f"<Content><![CDATA[{safe_text}]]></Content></xml>"
        )
        if encrypt:
            encrypted = encrypt_aes(reply, self.aes_key, self.app_id)
            nonce = os.urandom(8).hex()
            signature = hashlib.sha1(  # noqa: S324 - required by WeChat protocol
                "".join(sorted([self.token, str(now), nonce])).encode()
            ).hexdigest()
            return (
                f"<xml><Encrypt><![CDATA[{encrypted}]]></Encrypt>"
                f"<MsgSignature><![CDATA[{signature}]]></MsgSignature>"
                f"<TimeStamp>{now}</TimeStamp><Nonce><![CDATA[{nonce}]]></Nonce></xml>"
            )
        return reply

    async def send(self, payload: OutboundPayload) -> dict[str, Any]:
        if not self.access_token:
            raise RuntimeError("WeChat outbound access token is not configured")
        external = payload.context_key.split(":")[-1]
        cache_key = hashlib.sha256((external + "\0" + payload.text).encode()).hexdigest()
        if cache_key in self._sent:
            return {"cached": True, "message_id": self._sent[cache_key]}
        response = await self._client.post(
            "/cgi-bin/message/custom/send",
            params={"access_token": self.access_token},
            json={"touser": external, "msgtype": "text", "text": {"content": payload.text}},
        )
        response.raise_for_status()
        data = response.json()
        if int(data.get("errcode", 0) or 0) != 0:
            raise RuntimeError(f"WeChat send failed: {data.get('errmsg', 'unknown error')}")
        message_id = str(data.get("msgid") or cache_key[:16])
        self._sent[cache_key] = message_id
        return {"message_id": message_id}
    async def aclose(self) -> None:
        if self.client is None and hasattr(self._client, "aclose"):
            await self._client.aclose()
    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self.send(OutboundPayload(text=chunk, context_key=context_key, options={}))

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        return {"openid": external_id, "channel": self.channel}

    def duplicate(self, msg_id: str) -> bool:
        """Strict dedup: identical MsgId deliveries are dropped (Section 17)."""
        return msg_id in self._seen

    def mark_handled(self, msg_id: str, reply: str) -> None:
        self._seen[msg_id] = reply

    def capabilities(self) -> dict[str, Any]:
        return {"channel": self.channel, "aes": True, "dedup": True, "echo_verify": True}

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        return {}
