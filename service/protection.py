import hashlib
import hmac
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class Vault:
    def __init__(self, key=None):
        try:
            self._key = (
                key
                if key is not None
                else bytes.fromhex(os.environ["HARNESS_DATA_KEY"])
            )
            if len(self._key) != 32:
                raise ValueError
        except KeyError, ValueError:
            raise RuntimeError(
                "HARNESS_DATA_KEY must be 32 random bytes encoded as hex"
            ) from None
        self._box = AESGCM(self._key)

    def seal(self, scope, value):
        nonce = os.urandom(12)
        return nonce + self._box.encrypt(nonce, canonical(value), scope.encode())

    def open(self, scope, data):
        return json.loads(self._box.decrypt(data[:12], data[12:], scope.encode()))

    def fingerprint(self, data):
        return hmac.new(
            self._key, b"request:" + canonical(data), hashlib.sha256
        ).hexdigest()
