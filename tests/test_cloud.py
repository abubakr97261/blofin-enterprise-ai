"""Cloud backends tested against local simulators: KMS + Secrets Manager (moto), Redis (fakeredis)."""
import base64
import os

import pytest

moto = pytest.importorskip("moto")
fakeredis = pytest.importorskip("fakeredis")

from security.crypto import ALL_SCOPES, AccessDenied, Decryptor, KMSKeyProvider, encrypt, issue_grant  # noqa: E402

REGION = "ap-southeast-2"


@pytest.fixture()
def kms_env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "testing")
    with moto.mock_aws():
        import boto3
        kms = boto3.client("kms", region_name=REGION)
        for scope in ALL_SCOPES:
            key = kms.create_key(Description=scope)["KeyMetadata"]["KeyId"]
            kms.create_alias(AliasName="alias/blofin-ai/" + scope.replace(":", "-"), TargetKeyId=key)
        sm = boto3.client("secretsmanager", region_name=REGION)
        sm.create_secret(Name="blofin/grant-signing-key", SecretString=base64.b64encode(os.urandom(32)).decode())
        yield


def test_kms_envelope_roundtrip_and_context_binding(kms_env):
    p = KMSKeyProvider(region=REGION, grant_signing_key=b"s" * 32)
    env = encrypt(p, "CEO pay AUD 522,000", "rec:compensation", "BF0002#compensation")
    assert "522,000" not in str(env)
    dec = Decryptor(p)
    g = issue_grant(p.grant_signing_key, "BF0001", "r", {("rec:compensation", "BF0002#compensation")})
    assert dec.decrypt(env, g) == "CEO pay AUD 522,000"
    swapped = {**env, "rid": "BF0026#compensation"}  # KMS encryption context no longer matches
    with pytest.raises(AccessDenied):
        dec.decrypt(swapped, issue_grant(p.grant_signing_key, "BF0026", "r", {("rec:compensation", "BF0026#compensation")}))


def test_load_provider_reads_signing_key_from_secrets_manager(kms_env, monkeypatch):
    from security import keys
    monkeypatch.setenv("BLOFIN_KEY_PROVIDER", "kms")
    monkeypatch.setenv("BLOFIN_GRANT_KEY_SECRET", "blofin/grant-signing-key")
    keys.load_provider.cache_clear()
    try:
        p = keys.load_provider()
        assert isinstance(p, KMSKeyProvider) and len(p.grant_signing_key) == 32
    finally:
        keys.load_provider.cache_clear()


def test_redis_cache_backend_shared_between_instances():
    from rag.cache import RedisBackend
    server = fakeredis.FakeServer()
    a = RedisBackend("redis://x", client=fakeredis.FakeRedis(server=server, decode_responses=True))
    b = RedisBackend("redis://x", client=fakeredis.FakeRedis(server=server, decode_responses=True))
    a.put("e1", {"hits": 0, "answer": {"ct": "..."}})
    assert b.load()["e1"]["hits"] == 0           # second container sees the entry
    b.delete("e1")
    assert a.load() == {}
