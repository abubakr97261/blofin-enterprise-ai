"""Key management.

  python -m security.keys init     create .keys/keyring.json for local development

Provider selection (BLOFIN_KEY_PROVIDER):
  local (default)  KEKs + grant-signing key from the git-ignored local keyring
  kms              KEKs are AWS KMS customer-managed keys (alias/blofin-ai/<scope>); the grant-signing
                   key is read from AWS Secrets Manager (BLOFIN_GRANT_KEY_SECRET). Nothing secret on disk.
"""
import base64
import os
import sys
from functools import lru_cache
from pathlib import Path

from security.crypto import ALL_SCOPES, KMSKeyProvider, LocalKeyProvider

KEYRING = Path(__file__).resolve().parents[1] / ".keys" / "keyring.json"


@lru_cache(maxsize=1)
def load_provider():
    if os.getenv("BLOFIN_KEY_PROVIDER", "local") == "kms":
        import boto3

        region = os.getenv("AWS_REGION", "ap-southeast-2")
        secret = boto3.client("secretsmanager", region_name=region).get_secret_value(
            SecretId=os.environ["BLOFIN_GRANT_KEY_SECRET"])
        signing_key = secret.get("SecretBinary") or base64.b64decode(secret["SecretString"])
        return KMSKeyProvider(region=region, alias_prefix=os.getenv("BLOFIN_KMS_ALIAS_PREFIX", "alias/blofin-ai/"),
                              grant_signing_key=signing_key)
    return LocalKeyProvider(KEYRING)


if __name__ == "__main__":
    if sys.argv[1:] == ["init"]:
        if KEYRING.exists():
            sys.exit(f"Keyring already exists at {KEYRING}; delete it first to rotate (re-encrypt afterwards).")
        LocalKeyProvider.create(KEYRING)
        print(f"Created {KEYRING} with {len(ALL_SCOPES)} scope keys. Never commit this file.")
    else:
        sys.exit("usage: python -m security.keys init")
