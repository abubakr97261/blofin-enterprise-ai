"""Permission pre-filtered hybrid retrieval over the encrypted index.

1. Ask the policy engine which documents this user may read.
2. Score ONLY those chunks: dense cosine similarity + blind-index BM25.
3. Fuse the two rankings with Reciprocal Rank Fusion.
Returns chunk rows that still hold ciphertext; decryption happens later, under a grant.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from iam.engine import PolicyEngine, User
from rag.blind_index import bm25_scores, blind_tokens, derive_index_key
from rag.models import embed_query

ROOT = Path(__file__).resolve().parents[1]
RRF_K = 60


@dataclass
class Candidate:
    row: dict
    score: float


class Retriever:
    def __init__(self, engine: PolicyEngine, index_dir: Path | None = None, index_key_master: bytes = b""):
        index_dir = index_dir or ROOT / "data" / "index"
        self.engine = engine
        self.rows = [json.loads(l) for l in (index_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
        self.vectors = np.load(index_dir / "vectors.npy")
        self.index_key = derive_index_key(index_key_master)

    def search(self, user: User, query: str, k: int = 20, qvec=None) -> list[Candidate]:
        allowed_docs = self.engine.readable_doc_ids(user)
        idx = [i for i, r in enumerate(self.rows) if r["doc_id"] in allowed_docs]
        if not idx:
            return []
        # dense
        sims = self.vectors[idx] @ (embed_query(query) if qvec is None else qvec)
        dense_rank = [idx[j] for j in np.argsort(-sims)]
        # sparse (blind tokens), scored only over the allowed subset
        sparse = bm25_scores([self.rows[i]["tokens"] for i in idx], blind_tokens(self.index_key, query))
        sparse_rank = [idx[j] for j in np.argsort(-np.asarray(sparse)) if sparse[j] > 0]
        # reciprocal rank fusion
        fused: dict[int, float] = {}
        for ranking in (dense_rank, sparse_rank):
            for rank, i in enumerate(ranking[:k * 2], start=1):
                fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank)
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        return [Candidate(self.rows[i], fused[i]) for i in top]
