import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from service.migrate import upgrade
from service.store import Store


@pytest.fixture(autouse=True)
def offline_decisions(monkeypatch):
    for name in (
        "JEV_ENABLED",
        "JEV_FIXTURE",
        "TYPESAFE_API_KEY",
        "ALLOW_PIN",
        "CONTEXT_PROFILES",
        "ENABLE_SANDBOX",
        "MCP_DISABLED",
        "JEV_THRESHOLD",
        "APPROVAL_TTL",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def pg_raw():
    if not os.getenv("M3_TEST_URL"):
        pytest.skip("dedicated PostgreSQL required")
    url = make_url(os.environ["M3_TEST_URL"])
    assert url.get_backend_name() == "postgresql"
    admin = create_engine(url, hide_parameters=True)
    name = "test_" + uuid.uuid4().hex
    with admin.begin() as db:
        db.execute(text(f"create schema {name}"))
    store = Store(url.update_query_dict({"options": f"-csearch_path={name}"}))
    try:
        yield store
    finally:
        store.engine.dispose()
        with admin.begin() as db:
            db.execute(text(f"drop schema {name} cascade"))
        admin.dispose()


@pytest.fixture
def pg(pg_raw):
    upgrade(pg_raw.engine)
    return pg_raw


@pytest.fixture
def durable(pg):
    from service.protection import Vault
    from service.tasks import Queue

    return Queue(pg, Vault(os.urandom(32)), lease_seconds=2)
