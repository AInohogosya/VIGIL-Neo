from __future__ import annotations

from getpass import getpass
from pathlib import Path

from vigil.providers.secrets import SecretStore


def main() -> None:
    key = getpass("OpenRouter API key: ").strip()
    if not key:
        raise SystemExit("No API key was provided.")
    store = SecretStore.detect(Path.home() / ".local" / "share" / "vigil" / "vault")
    store.set("openrouter:api_key", key)
    print("OpenRouter API key stored securely.")


if __name__ == "__main__":
    main()
