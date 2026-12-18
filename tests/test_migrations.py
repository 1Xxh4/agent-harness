import os

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy import inspect

from service.migrate import upgrade
from service.protection import Vault
from service.store import Base


def test_empty(pg):
    assert {
        "runtime_tasks",
        "runtime_checkpoints",
        "runtime_events",
        "runtime_attempts",
        "runtime_tools",
    } <= set(inspect(pg.engine).get_table_names())
    upgrade(pg.engine, down=True)
    assert "runtime_tasks" not in inspect(pg.engine).get_table_names()


def test_legacy(pg_raw):
    Base.metadata.create_all(pg_raw.engine)
    pg_raw.create("legacy")
    pg_raw.change("legacy", status="running")
    pg_raw.change("legacy", event={"kind": "model"})
    upgrade(pg_raw.engine)
    upgrade(pg_raw.engine)
    assert pg_raw.get("legacy").events[0]["kind"] == "model"
    upgrade(pg_raw.engine, down=True)
    assert pg_raw.get("legacy").status == "running"


def test_protection(monkeypatch):
    monkeypatch.delenv("HARNESS_DATA_KEY", raising=False)
    with pytest.raises(RuntimeError):
        Vault()
    vault = Vault(os.urandom(32))
    payload = vault.seal("task", "private_message")
    assert (
        b"private_message" not in payload
        and vault.open("task", payload) == "private_message"
    )
    with pytest.raises(InvalidTag):
        vault.open("other", payload)
