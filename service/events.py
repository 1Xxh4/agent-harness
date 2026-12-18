"""Volatile bounded previews. Authoritative task events live in Store."""

from collections import OrderedDict
from threading import Lock


class Previews:
    def __init__(self):
        self.lock = Lock()
        self.buffers = OrderedDict()

    def append(self, key, text):
        with self.lock:
            self.buffers[key] = (self.buffers.get(key, "") + text)[-16000:]
            if len(self.buffers) > 64:
                self.buffers.popitem(last=False)

    def clear(self, key):
        with self.lock:
            self.buffers.pop(key, None)

    def get(self, key):
        with self.lock:
            return self.buffers.get(key, "")
