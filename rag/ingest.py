"""Ingestion job: source documents -> encrypted, searchable index.

  python -m rag.ingest

Runs inside the trusted ingestion environment (in AWS: a task role that may read the source
bucket and call kms:GenerateDataKey, but not kms:Decrypt). Output in data/index/:
  chunks.jsonl  one line per chunk: doc_id, chunk_id, plaintext ACL labels, blind tokens,
                encrypted chunk text (envelope)
  vectors.npy   dense embeddings, row-aligned with chunks.jsonl
  manifest.json document versions + content hashes (used later to invalidate the FAQ cache)
"""
import hashlib
import json
from pathlib import Path

import numpy as np
import yaml

from rag.blind_index import blind_tokens, derive_index_key
from rag.chunking import chunk_document
from rag.models import embed_passages
from security.crypto import encrypt
from security.keys import load_provider

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "documents"
OUT = ROOT / "data" / "index"


def main() -> None:
    provider = load_provider()
    index_key = derive_index_key(provider.grant_signing_key)
    OUT.mkdir(parents=True, exist_ok=True)

    rows, texts, manifest = [], [], {}
    for path in sorted(SRC.rglob("*.md")):
        _, front, body = path.read_text(encoding="utf-8").split("---", 2)
        meta = yaml.safe_load(front)
        doc_id, scope = meta["doc_id"], f"doc:{meta['classification']}"
        chunks = chunk_document(meta["title"], body.strip())
        manifest[doc_id] = {"version": meta["version"], "effective_date": str(meta["effective_date"]),
                            "sha256": hashlib.sha256(body.encode()).hexdigest(), "chunks": len(chunks)}
        for i, text in enumerate(chunks):
            chunk_id = f"{doc_id}#c{i:03d}"
            rows.append({
                "doc_id": doc_id,
                "chunk_id": chunk_id,
                "classification": meta["classification"],
                "department": meta["department"],
                "access": meta["access"],
                "tokens": blind_tokens(index_key, text),
                "text": encrypt(provider, text, scope, chunk_id),
            })
            texts.append(text)

    vectors = embed_passages(texts)
    with open(OUT / "chunks.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    np.save(OUT / "vectors.npy", vectors)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Indexed {len(manifest)} documents -> {len(rows)} encrypted chunks, vectors {vectors.shape}")


if __name__ == "__main__":
    main()
