"""Ingestion job (ECS task, run on demand or on a schedule).

source bucket (plaintext docs, HR export)  ->  encrypt with KMS  ->  index bucket (ciphertext + vectors)
Then stale FAQ-cache entries are invalidated. Restart the app service afterwards to load the new index.

The ingestion task role may read the source bucket and call kms:GenerateDataKey, but has no kms:Decrypt:
it can lock data, never unlock it.
"""
import os
import subprocess
import sys
from pathlib import Path

from deploy.s3sync import download_prefix, upload_dir

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    print("+", " ".join(args), flush=True)
    subprocess.run([sys.executable, *args], check=True, cwd=ROOT)


if __name__ == "__main__":
    src, dst = os.environ["BLOFIN_SOURCE_BUCKET"], os.environ["BLOFIN_INDEX_BUCKET"]
    download_prefix(src, "documents/", ROOT / "data" / "documents")
    download_prefix(src, "structured/", ROOT / "data" / "structured")
    run("-m", "security.encrypt_data")
    run("-m", "rag.ingest")
    for prefix in ("secure", "index"):
        print(f"uploaded {upload_dir(ROOT / 'data' / prefix, dst, prefix)} files to s3://{dst}/{prefix}/", flush=True)
    if os.getenv("BLOFIN_REDIS_URL"):
        run("-m", "rag.cache", "invalidate")
