"""Envelope encryption + grant-gated decryption for everything the AI system stores.

Design
------
* Every protected value (document body, chunk, employee field group) is encrypted with its own
  random 256-bit data key (DEK) using AES-256-GCM.
* The DEK is wrapped by a key-encryption key (KEK) chosen by the value's SCOPE, e.g.
  ``rec:compensation`` or ``doc:restricted``. In production the KEKs are AWS KMS keys
  (``KMSKeyProvider``); locally they live in a git-ignored keyring (``LocalKeyProvider``).
* Additional authenticated data (AAD) binds each ciphertext to its resource id and scope, so a
  ciphertext copied onto another record fails to decrypt.
* Nothing decrypts without a ``Grant``: a short-lived, HMAC-signed statement from the policy
  engine listing exactly which (scope, resource) pairs a given user may read for this request.
* Every decrypt attempt, allowed or denied, is appended to an audit log.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FORMAT_VERSION = 1

DOC_SCOPES = ["doc:internal", "doc:confidential", "doc:restricted"]
RECORD_SCOPES = ["rec:directory", "rec:employment", "rec:leave", "rec:performance", "rec:compensation", "rec:personal"]
ALL_SCOPES = DOC_SCOPES + RECORD_SCOPES


class AccessDenied(Exception):
    """Raised when a decrypt is attempted without a valid grant for that exact resource."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


def _aad(scope: str, resource_id: str) -> bytes:
    return json.dumps({"v": FORMAT_VERSION, "scope": scope, "rid": resource_id}, sort_keys=True).encode()


# ---------------------------------------------------------------------------
# Key providers (the KEK holders)
# ---------------------------------------------------------------------------
class LocalKeyProvider:
    """Development stand-in for KMS: one AES-256 KEK per scope in a local keyring file."""

    def __init__(self, keyring_path: str | Path):
        self.path = Path(keyring_path)
        if not self.path.exists():
            raise FileNotFoundError(f"Keyring not found at {self.path}. Run: python -m security.keys init")
        data = json.loads(self.path.read_text())
        self._keks = {s: _unb64(k) for s, k in data["keks"].items()}
        self.grant_signing_key = _unb64(data["grant_signing_key"])

    @staticmethod
    def create(keyring_path: str | Path) -> "LocalKeyProvider":
        path = Path(keyring_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"keks": {s: _b64(AESGCM.generate_key(256)) for s in ALL_SCOPES},
                "grant_signing_key": _b64(os.urandom(32))}
        path.write_text(json.dumps(data, indent=2))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return LocalKeyProvider(path)

    def key_id(self, scope: str) -> str:
        return f"local/{scope}"

    def generate_data_key(self, scope: str, resource_id: str) -> tuple[bytes, str]:
        dek = AESGCM.generate_key(256)
        nonce = os.urandom(12)
        wrapped = nonce + AESGCM(self._keks[scope]).encrypt(nonce, dek, _aad(scope, resource_id))
        return dek, _b64(wrapped)

    def unwrap(self, scope: str, resource_id: str, wrapped_b64: str) -> bytes:
        raw = _unb64(wrapped_b64)
        return AESGCM(self._keks[scope]).decrypt(raw[:12], raw[12:], _aad(scope, resource_id))


class KMSKeyProvider:
    """Production: one customer-managed AWS KMS key per scope (alias/blofin-ai/<scope>).

    The encryption context binds each data key to its scope and resource, and KMS key policies
    restrict kms:Decrypt to the decryption service's IAM role, so a compromised vector store or
    cache never yields plaintext on its own.
    """

    def __init__(self, region: str = "ap-southeast-2", alias_prefix: str = "alias/blofin-ai/",
                 grant_signing_key: bytes | None = None):
        import boto3  # imported lazily so local development needs no AWS SDK

        self.kms = boto3.client("kms", region_name=region)
        self.alias_prefix = alias_prefix
        self.grant_signing_key = grant_signing_key or b""  # loaded from Secrets Manager in production

    def key_id(self, scope: str) -> str:
        return self.alias_prefix + scope.replace(":", "-")

    def generate_data_key(self, scope: str, resource_id: str) -> tuple[bytes, str]:
        r = self.kms.generate_data_key(KeyId=self.key_id(scope), KeySpec="AES_256",
                                       EncryptionContext={"scope": scope, "rid": resource_id})
        return r["Plaintext"], _b64(r["CiphertextBlob"])

    def unwrap(self, scope: str, resource_id: str, wrapped_b64: str) -> bytes:
        r = self.kms.decrypt(CiphertextBlob=_unb64(wrapped_b64),
                             EncryptionContext={"scope": scope, "rid": resource_id})
        return r["Plaintext"]


# ---------------------------------------------------------------------------
# Encryption
# ---------------------------------------------------------------------------
def encrypt(provider, plaintext: str, scope: str, resource_id: str) -> dict:
    """Encrypt one value. Returns a self-describing JSON-safe envelope."""
    if scope not in ALL_SCOPES:
        raise ValueError(f"Unknown scope {scope}")
    dek, wrapped = provider.generate_data_key(scope, resource_id)
    nonce = os.urandom(12)
    ct = AESGCM(dek).encrypt(nonce, plaintext.encode("utf-8"), _aad(scope, resource_id))
    return {"v": FORMAT_VERSION, "scope": scope, "rid": resource_id, "kid": provider.key_id(scope),
            "dek": wrapped, "nonce": _b64(nonce), "ct": _b64(ct)}


# ---------------------------------------------------------------------------
# Grants (issued by the policy engine) and the decryption gate
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Grant:
    user_id: str
    request_id: str
    allowed: frozenset[tuple[str, str]]  # {(scope, resource_id)}
    expires_at: float
    signature: str = ""

    def _payload(self) -> bytes:
        return json.dumps({"u": self.user_id, "r": self.request_id, "a": sorted(self.allowed),
                           "e": round(self.expires_at, 3)}, sort_keys=True).encode()


def issue_grant(signing_key: bytes, user_id: str, request_id: str, allowed: set[tuple[str, str]],
                ttl_seconds: int = 60) -> Grant:
    """Only the policy engine calls this, after it has evaluated the access rules."""
    g = Grant(user_id, request_id, frozenset(allowed), time.time() + ttl_seconds)
    sig = hmac.new(signing_key, g._payload(), hashlib.sha256).hexdigest()
    return Grant(g.user_id, g.request_id, g.allowed, g.expires_at, sig)


@dataclass
class Decryptor:
    """The only component that turns ciphertext back into text."""

    provider: object
    audit_path: Path | None = None
    _log: list = field(default_factory=list)

    def _audit(self, grant: Grant | None, envelope: dict, outcome: str, reason: str = "") -> None:
        rec = {"ts": time.time(), "user": grant.user_id if grant else None,
               "request": grant.request_id if grant else None, "scope": envelope.get("scope"),
               "resource": envelope.get("rid"), "outcome": outcome, "reason": reason}
        self._log.append(rec)
        if self.audit_path:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")

    def _verify(self, grant: Grant) -> None:
        expected = hmac.new(self.provider.grant_signing_key, grant._payload(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, grant.signature):
            raise AccessDenied("invalid grant signature")
        if time.time() > grant.expires_at:
            raise AccessDenied("grant expired")

    def decrypt(self, envelope: dict, grant: Grant | None) -> str:
        try:
            if grant is None:
                raise AccessDenied("no grant")
            self._verify(grant)
            if (envelope["scope"], envelope["rid"]) not in grant.allowed:
                raise AccessDenied("resource not in grant")
            dek = self.provider.unwrap(envelope["scope"], envelope["rid"], envelope["dek"])
            pt = AESGCM(dek).decrypt(_unb64(envelope["nonce"]), _unb64(envelope["ct"]),
                                     _aad(envelope["scope"], envelope["rid"]))
        except AccessDenied as e:
            self._audit(grant, envelope, "deny", str(e))
            raise
        except Exception as e:  # noqa: BLE001  AES-GCM InvalidTag, malformed data, or KMS refusing to unwrap
            self._audit(grant, envelope, "deny", f"integrity failure: {type(e).__name__}")
            raise AccessDenied("ciphertext failed integrity check") from e
        self._audit(grant, envelope, "allow")
        return pt.decode("utf-8")
