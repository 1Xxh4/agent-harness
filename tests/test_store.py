import os

import pytest

from service.store import Base, Store


def test_store(tmp_path):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    store = Store(url)
    Base.metadata.create_all(store.engine)
    from uuid import uuid4

    key = str(uuid4())
    store.create(key)
    assert store.get(key).status == "queued"
    store.change(key, status="running")
    store.change(key, event={"kind": "model"})
    store.change(key, status="succeeded", result="ok")
    with pytest.raises(ValueError):
        store.change(key, status="running")
    assert store.get(key).events[0]["at"]
    assert store.recent()[0].result == "ok"
    store.engine.dispose()
