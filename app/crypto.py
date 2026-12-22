"""tenant credential encryption. AES-256-GCM, a fresh random 96-bit nonce per encryption, the tenant
id bound in as associated data so a ciphertext copied to another tenant's row fails to decrypt.

keys come from the environment and nowhere else:

  CREDENTIAL_ENCRYPTION_KEYS    "id1:<base64 of 32 bytes>,id2:<...>"   every key that may still decrypt
  CREDENTIAL_ACTIVE_KEY_ID      the id new encryptions use              must be one of the above
  TENANT_LOOKUP_SECRET          HMAC key for the tenant lookup hash     at least 32 bytes

there is no default for any of them. nothing here ever includes plaintext, key material or
ciphertext in an exception message.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
from typing import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12
KEY_BYTES = 32
_KEY_ID = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")


class CryptoConfigError(RuntimeError):
    pass


class UnknownKeyId(Exception):
    """ciphertext names a key this process does not hold. fails closed, the id is not a secret."""


class DecryptionFailed(Exception):
    """wrong key, wrong tenant, or the stored bytes were changed. deliberately says nothing more."""


class Secret:
    """holds a credential. printing, formatting, logging and pickling show a mask. the value comes
    out through reveal(), which should be called at the moment of the outbound request."""
    __slots__ = ("_v",)

    def __init__(self, value: str):
        object.__setattr__(self, "_v", value)

    def reveal(self) -> str:
        return self._v

    def __setattr__(self, *_):
        raise AttributeError("Secret is immutable")

    def __repr__(self) -> str:
        return "Secret(****)"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return "****"

    def __reduce__(self):
        raise TypeError("Secret cannot be pickled")

    def __eq__(self, other) -> bool:
        return isinstance(other, Secret) and hmac.compare_digest(self._v.encode(), other._v.encode())

    __hash__ = None  # type: ignore[assignment]


class Keyring:
    def __init__(self, keys: Mapping[str, bytes], active: str):
        for kid, k in keys.items():
            if not _KEY_ID.match(kid):
                raise CryptoConfigError("CFG_INVALID CREDENTIAL_ENCRYPTION_KEYS: bad key id")
            if len(k) != KEY_BYTES:
                raise CryptoConfigError(f"CFG_INVALID CREDENTIAL_ENCRYPTION_KEYS: key {kid} is not 32 bytes")
        if active not in keys:
            raise CryptoConfigError("CFG_INVALID CREDENTIAL_ACTIVE_KEY_ID: not in CREDENTIAL_ENCRYPTION_KEYS")
        self._aes = {kid: AESGCM(k) for kid, k in keys.items()}
        self.active = active

    def __repr__(self) -> str:
        return f"Keyring(ids={sorted(self._aes)}, active={self.active!r})"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Keyring":
        raw = (env.get("CREDENTIAL_ENCRYPTION_KEYS") or "").strip()
        active = (env.get("CREDENTIAL_ACTIVE_KEY_ID") or "").strip()
        if not raw:
            raise CryptoConfigError("CFG_MISSING CREDENTIAL_ENCRYPTION_KEYS")
        if not active:
            raise CryptoConfigError("CFG_MISSING CREDENTIAL_ACTIVE_KEY_ID")
        keys: dict[str, bytes] = {}
        for part in raw.split(","):
            kid, sep, b64 = part.strip().partition(":")
            if not sep:
                raise CryptoConfigError("CFG_INVALID CREDENTIAL_ENCRYPTION_KEYS: expected id:base64")
            try:
                keys[kid] = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                raise CryptoConfigError(f"CFG_INVALID CREDENTIAL_ENCRYPTION_KEYS: key {kid} is not base64") from None
        return cls(keys, active)

    def encrypt(self, secret: Secret, tenant_id: int) -> tuple[str, bytes]:
        nonce = os.urandom(NONCE_BYTES)
        ct = self._aes[self.active].encrypt(nonce, secret.reveal().encode(), _aad(tenant_id))
        return self.active, nonce + ct

    def decrypt(self, key_id: str, blob: bytes, tenant_id: int) -> Secret:
        aes = self._aes.get(key_id)
        if aes is None:
            raise UnknownKeyId(key_id)
        if len(blob) < NONCE_BYTES + 16:
            raise DecryptionFailed()
        try:
            return Secret(aes.decrypt(bytes(blob[:NONCE_BYTES]), bytes(blob[NONCE_BYTES:]), _aad(tenant_id)).decode())
        except (InvalidTag, UnicodeDecodeError):
            raise DecryptionFailed() from None


def _aad(tenant_id: int) -> bytes:
    return f"tenant:{tenant_id}".encode()


def lookup_hash(secret: Secret, lookup_key: bytes) -> str:
    """what goes in tenants.key_hash: an HMAC, so a leaked table cannot be used to test guesses
    without the server secret."""
    return hmac.new(lookup_key, secret.reveal().encode(), hashlib.sha256).hexdigest()


def lookup_key_from_env(env: Mapping[str, str] = os.environ) -> bytes:
    v = (env.get("TENANT_LOOKUP_SECRET") or "").encode()
    if not v:
        raise CryptoConfigError("CFG_MISSING TENANT_LOOKUP_SECRET")
    if len(v) < 32:
        raise CryptoConfigError("CFG_INVALID TENANT_LOOKUP_SECRET: shorter than 32 bytes")
    return v


def require_startup(env: Mapping[str, str], app_env: str | None) -> None:
    """production will not boot without usable keys. other environments find out when they first
    need to store a credential."""
    if app_env == "production":
        Keyring.from_env(env)
        lookup_key_from_env(env)
