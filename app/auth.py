"""Authentication: who is asking.

Two modes, chosen by environment:
* local (default): this service signs short-lived HS256 tokens for the demo persona login.
  The signing key is derived from the local keyring, so it is never in code or git.
* cognito (production, Phase 7): tokens are issued by Amazon Cognito and verified here with the
  user pool's public keys (RS256, JWKS). Set BLOFIN_AUTH_MODE=cognito, BLOFIN_COGNITO_ISSUER,
  BLOFIN_COGNITO_CLIENT_ID.

Either way the token only proves the employee id. Role, level, department and team are then read
from the HR system of record (the policy engine's directory), never from the token or the chat.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

import jwt

TOKEN_TTL_SECONDS = 60 * 60
ALGORITHM = "HS256"


class AuthError(Exception):
    pass


def derive_token_key(master: bytes) -> bytes:
    return hmac.new(master, b"blofin-session-token-v1", hashlib.sha256).digest()


class Authenticator:
    def __init__(self, master_key: bytes):
        self.mode = os.getenv("BLOFIN_AUTH_MODE", "local")
        self._key = derive_token_key(master_key)
        if self.mode == "cognito":
            self.issuer = os.environ["BLOFIN_COGNITO_ISSUER"]          # https://cognito-idp.<region>.amazonaws.com/<pool>
            self.client_id = os.environ["BLOFIN_COGNITO_CLIENT_ID"]
            self._jwks = jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json")

    def issue(self, employee_id: str, ttl: int = TOKEN_TTL_SECONDS) -> str:
        if self.mode != "local":
            raise AuthError("Tokens are issued by Cognito in this mode")
        now = int(time.time())
        return jwt.encode({"sub": employee_id, "iat": now, "exp": now + ttl, "iss": "blofin-ai-local",
                           "aud": "blofin-ai"}, self._key, algorithm=ALGORITHM)

    def verify(self, token: str) -> str:
        """Return the employee id from a valid token, else raise AuthError."""
        try:
            if self.mode == "cognito":
                key = self._jwks.get_signing_key_from_jwt(token).key
                claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, audience=self.client_id,
                                    options={"require": ["exp", "iat", "sub"]})
                return claims["custom:employee_id"]
            claims = jwt.decode(token, self._key, algorithms=[ALGORITHM], audience="blofin-ai", issuer="blofin-ai-local",
                                options={"require": ["exp", "iat", "sub"]})
            return claims["sub"]
        except (jwt.PyJWTError, KeyError) as e:
            raise AuthError(type(e).__name__) from e
