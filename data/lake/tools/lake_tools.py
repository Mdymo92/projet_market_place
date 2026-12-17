"""Outil S3 pour le lake (MinIO).

lake_tools.py init          attend MinIO, puis crée les buckets des zones (idempotent)
lake_tools.py ls <bucket>   liste les objets d'un bucket, une clé par ligne
"""

import os
import sys
import time

import boto3
from botocore.exceptions import BotoCoreError, ClientError

BUCKETS = ["raw", "staging", "curated", "consumption", "quarantine", "checkpoints", "backups"]


def client():
    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT", "http://minio:9000"),
        aws_access_key_id=os.environ["MINIO_ROOT_USER"],
        aws_secret_access_key=os.environ["MINIO_ROOT_PASSWORD"],
        region_name="us-east-1",
    )


def wait_ready(s3, seconds: int = 120) -> None:
    deadline = time.time() + seconds
    while True:
        try:
            s3.list_buckets()
            return
        except (BotoCoreError, ClientError) as exc:
            if time.time() > deadline:
                raise SystemExit(f"MinIO not reachable: {exc}") from exc
            time.sleep(2)


def init() -> None:
    s3 = client()
    wait_ready(s3)
    existing = {b["Name"] for b in s3.list_buckets()["Buckets"]}
    for name in BUCKETS:
        if name not in existing:
            s3.create_bucket(Bucket=name)
    print("buckets ready: " + ", ".join(BUCKETS))


def ls(bucket: str) -> None:
    s3 = client()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            print(obj["Key"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["init"]:
        init()
    elif sys.argv[1:2] == ["ls"] and len(sys.argv) == 3:
        ls(sys.argv[2])
    else:
        raise SystemExit(__doc__)
