"""Blind keyword index: BM25 over keyed-hash tokens.

The sparse index must store terms to match on. Storing plain words would leak content
("dividend", "Harbourline"), so each token is replaced by HMAC-SHA256(key, token). Queries are
hashed the same way, so exact-term matching still works, but the stored index reveals nothing
without the key. The key is derived from the keyring with a dedicated label (key separation).
"""
import hashlib
import hmac
import re

from rank_bm25 import BM25Plus

_STOP = set("a an the of to in on for and or is are was were be by with as at from that this it i my me our we "
            "you your what how who when which does do can much many".split())


def derive_index_key(master: bytes) -> bytes:
    return hmac.new(master, b"blofin-blind-index-v1", hashlib.sha256).digest()


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:[.,][0-9]+)*", text.lower()) if t not in _STOP]


def blind_tokens(key: bytes, text: str) -> list[str]:
    return [hmac.new(key, t.encode(), hashlib.sha256).hexdigest()[:20] for t in tokenize(text)]


def bm25_scores(corpus_tokens: list[list[str]], query_tokens: list[str]) -> list[float]:
    if not corpus_tokens or not query_tokens:
        return [0.0] * len(corpus_tokens)
    return list(BM25Plus(corpus_tokens).get_scores(query_tokens))
