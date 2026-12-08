"""Local embedding and re-ranking models (no data leaves the machine / VPC)."""
import os
from functools import lru_cache

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

EMBED_MODEL = os.getenv("BLOFIN_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
RERANK_MODEL = os.getenv("BLOFIN_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _load(cls, name):
    """Use the locally cached model (no network call, no Hub warning); download only on first run."""
    try:
        from transformers.utils import logging as hf_logging
        hf_logging.disable_progress_bar()
    except Exception:
        pass
    try:
        return cls(name, local_files_only=True)
    except Exception:
        return cls(name)


@lru_cache(maxsize=1)
def _embedder():
    from sentence_transformers import SentenceTransformer
    return _load(SentenceTransformer, EMBED_MODEL)


@lru_cache(maxsize=1)
def _reranker():
    from sentence_transformers import CrossEncoder
    return _load(CrossEncoder, RERANK_MODEL)


def embed_passages(texts: list[str]) -> np.ndarray:
    return np.asarray(_embedder().encode(texts, normalize_embeddings=True, batch_size=32), dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    q = (BGE_QUERY_PREFIX + text) if "bge" in EMBED_MODEL.lower() else text
    return np.asarray(_embedder().encode([q], normalize_embeddings=True)[0], dtype=np.float32)


def rerank(query: str, passages: list[str]) -> list[float]:
    if not passages:
        return []
    return [float(s) for s in _reranker().predict([(query, p) for p in passages])]
