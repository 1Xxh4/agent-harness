"""Explicitly tick a worker after submission for the original single-process M2 tests."""

import os

from fastapi.testclient import TestClient

from service.api import create_app
from service.migrate import upgrade
from service.protection import Vault
from service.store import Store
from service.worker import Worker


class RuntimeClient(TestClient):
    def __init__(self, url, model=None):
        store = Store(url)
        upgrade(store.engine)
        store.engine.dispose()
        super().__init__(create_app(url, model, vault=Vault(os.urandom(32))))

    def post(self, *args, **kwargs):
        response = super().post(*args, **kwargs)
        if response.status_code == 202:
            s = self.app.state
            assert Worker(s.queue, s.models, s.registry).once()
        return response
