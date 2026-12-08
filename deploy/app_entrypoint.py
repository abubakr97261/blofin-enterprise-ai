"""App container start: pull the encrypted store + index from S3, then serve.

The app task role may read only the index bucket (ciphertext + vectors) and call kms:Decrypt.
It cannot read the plaintext source bucket.
"""
import os
from pathlib import Path

from deploy.s3sync import download_prefix

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    bucket = os.environ["BLOFIN_INDEX_BUCKET"]
    for prefix in ("secure", "index"):
        n = download_prefix(bucket, f"{prefix}/", ROOT / "data" / prefix)
        print(f"pulled {n} objects from s3://{bucket}/{prefix}/", flush=True)
    # nosec B104: containers must listen on all interfaces; the security group only admits the internal ALB
    os.execvp("uvicorn", ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000",  # nosec B104
                          "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"])
