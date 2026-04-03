from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable
from urllib.request import Request, urlopen

import boto3

from .config import Settings


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int
    last_modified: datetime


class StorageClient:
    def upload_bytes(self, key: str, payload: bytes, content_type: str, dry_run: bool = False) -> None:
        raise NotImplementedError

    def download_bytes(self, key: str) -> bytes:
        raise NotImplementedError

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        raise NotImplementedError

    def delete_objects(self, keys: Iterable[str], dry_run: bool = False) -> int:
        raise NotImplementedError

    def total_usage_bytes(self) -> int | None:
        raise NotImplementedError


class NullStorageClient(StorageClient):
    def upload_bytes(self, key: str, payload: bytes, content_type: str, dry_run: bool = False) -> None:
        return None

    def download_bytes(self, key: str) -> bytes:
        raise FileNotFoundError(key)

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        return []

    def delete_objects(self, keys: Iterable[str], dry_run: bool = False) -> int:
        return len(list(keys))

    def total_usage_bytes(self) -> int | None:
        return 0


class S3CompatibleStorageClient(StorageClient):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.validate_storage_config()
        self.bucket_name = settings.r2_bucket_name
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name=settings.r2_region_name,
        )

    def upload_bytes(self, key: str, payload: bytes, content_type: str, dry_run: bool = False) -> None:
        if dry_run:
            return
        self._client.put_object(
            Bucket=self.bucket_name,
            Key=key,
            Body=payload,
            ContentType=content_type,
            ContentEncoding="gzip",
        )

    def download_bytes(self, key: str) -> bytes:
        response = self._client.get_object(Bucket=self.bucket_name, Key=key)
        return response["Body"].read()

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        paginator = self._client.get_paginator("list_objects_v2")
        objects: list[ObjectInfo] = []
        for page in paginator.paginate(Bucket=self.bucket_name, Prefix=prefix):
            for item in page.get("Contents", []):
                objects.append(
                    ObjectInfo(
                        key=item["Key"],
                        size=item["Size"],
                        last_modified=item["LastModified"],
                    )
                )
        return objects

    def delete_objects(self, keys: Iterable[str], dry_run: bool = False) -> int:
        key_list = [key for key in keys if key]
        if dry_run or not key_list:
            return len(key_list)
        deleted = 0
        for start in range(0, len(key_list), 1000):
            chunk = key_list[start : start + 1000]
            self._client.delete_objects(
                Bucket=self.bucket_name,
                Delete={"Objects": [{"Key": key} for key in chunk]},
            )
            deleted += len(chunk)
        return deleted

    def total_usage_bytes(self) -> int | None:
        if not self.settings.cloudflare_account_id or not self.settings.cloudflare_api_token:
            return None
        now = datetime.now(timezone.utc)
        start = (now - timedelta(hours=2)).isoformat()
        end = now.isoformat()
        query = """
        query R2StorageUsage($accountTag: string!, $startDate: Time, $endDate: Time) {
          viewer {
            accounts(filter: { accountTag: $accountTag }) {
              r2StorageAdaptiveGroups(
                limit: 10000
                filter: { datetime_geq: $startDate, datetime_leq: $endDate }
                orderBy: [datetime_DESC]
              ) {
                max {
                  payloadSize
                  metadataSize
                }
              }
            }
          }
        }
        """
        request = Request(
            "https://api.cloudflare.com/client/v4/graphql",
            data=json.dumps(
                {
                    "query": query,
                    "variables": {
                        "accountTag": self.settings.cloudflare_account_id,
                        "startDate": start,
                        "endDate": end,
                    },
                }
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.cloudflare_api_token}",
            },
            method="POST",
        )
        with urlopen(request) as response:
            payload = json.loads(response.read().decode("utf-8"))
        groups = payload["data"]["viewer"]["accounts"][0]["r2StorageAdaptiveGroups"]
        total = 0
        for group in groups:
            max_values = group.get("max") or {}
            total += int(max_values.get("payloadSize") or 0) + int(max_values.get("metadataSize") or 0)
        return total
