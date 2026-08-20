# 開発ガイド

## 前提

`pyproject.toml` は Python `>=3.11` を要求します。主要 runtime 依存は Textual、Typer、PyYAML、HTTPX、cryptography、keyring、prometheus-client、platformdirs です。test extra には pytest、pytest-asyncio、pytest-timeout、ruff、mypy が含まれます。

## ローカルセットアップ

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -U pip
./.venv/bin/python -m pip install -e '.[tests]'
./.venv/bin/vigil --help
```

この手順は provider key、Redis、Ollama、Telegram token を設定しません。関連機能を動かす場合は各自で準備が必要です。

## 検証

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/ruff check src tests
./.venv/bin/mypy src
```

2026-08-16 に既存 `.venv` で実行した `pytest -q` は **309 passed、1 failed** でした。失敗箇所は `tests/test_resilience.py::TestChatBridgeSurvival::test_start_loop_survives_core_crash` です。現行の `_ChatBridge.start_loop()` が `runtime.undercurrent` を前提とする一方、このテストの stub runtime には属性がありません。したがって、この作業ツリーを「全テスト通過」とは扱いません。

## 変更時の最低確認

コード変更では、関連テスト、CLI help、必要なら手動で `vigil env verify` を確認してください。Web、provider、Telegram の実接続はテストの mock と別物なので、実キーを使う前に隔離した Demesne と最小権限で検証してください。
