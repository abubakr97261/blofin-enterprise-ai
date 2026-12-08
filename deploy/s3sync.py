"""Small S3 helpers (boto3) used by the container entrypoints."""
from pathlib import Path

import boto3


def download_prefix(bucket: str, prefix: str, dest: Path) -> int:
    s3, n = boto3.client("s3"), 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            target = dest / obj["Key"][len(prefix):].lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, obj["Key"], str(target))
            n += 1
    return n


def upload_dir(src: Path, bucket: str, prefix: str) -> int:
    s3, n = boto3.client("s3"), 0
    for f in src.rglob("*"):
        if f.is_file():
            s3.upload_file(str(f), bucket, f"{prefix}/{f.relative_to(src).as_posix()}",
                           ExtraArgs={"ServerSideEncryption": "aws:kms"})
            n += 1
    return n
