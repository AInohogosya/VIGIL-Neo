"""Shared fixtures for the VIGIL test suite (Section 31)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from vigil.common.demesne import scaffold_demesne
from vigil.common.loom import Loom
from vigil.common.memorydb import MemoryStore


@pytest.fixture
def demesne(tmp_path: Path) -> Path:
    root = tmp_path / "demesne"
    scaffold_demesne(root)
    return root


@pytest.fixture
def memory(demesne: Path) -> MemoryStore:
    return MemoryStore(demesne / "memory" / "memory.db")


@pytest.fixture
def loom(demesne: Path) -> Loom:
    return Loom(demesne)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean_redactor():
    from vigil.common.redact import redactor

    redactor()._secrets.clear()
    yield
    redactor()._secrets.clear()
