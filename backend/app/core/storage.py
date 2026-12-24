"""Private file storage behind one small interface: local disk, or an S3-type store (plan-ui-speed phase 4)."""
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class Storage(Protocol):
    def put(self, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def usage_fraction(self) -> float: ...


class LocalStorage:
    """Files get a new random name. The folder is never served directly."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not key.isalnum():
            raise ValueError("bad storage key")
        return self.root / key[:2] / key

    def put(self, data: bytes) -> str:
        key = uuid.uuid4().hex
        path = self._path(key)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def usage_fraction(self) -> float:
        u = shutil.disk_usage(self.root)
        return u.used / u.total


class S3Storage:
    """Files in one private bucket of an S3-type store, so API and worker copies on more than one server
    share them. Keys are random, as on disk. The bucket must not be public."""

    def __init__(self, bucket: str, client=None):
        if client is None:
            import boto3  # only needed when this store is chosen

            s = get_settings()
            client = boto3.client("s3", endpoint_url=s.s3_endpoint or None, region_name=s.s3_region,
                                  aws_access_key_id=s.s3_access_key or None,
                                  aws_secret_access_key=s.s3_secret_key or None)
        self.client, self.bucket = client, bucket

    def put(self, data: bytes) -> str:
        key = uuid.uuid4().hex
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key

    def get(self, key: str) -> bytes:
        if not key.isalnum():
            raise ValueError("bad storage key")
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        if key.isalnum():
            self.client.delete_object(Bucket=self.bucket, Key=key)

    def usage_fraction(self) -> float:
        return 0.0  # no disk of ours fills up, so the disk alert and the upload stop at 90% do not apply


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        if s.storage_backend == "s3":
            _storage = S3Storage(s.s3_bucket)
        elif s.storage_backend == "local":
            _storage = LocalStorage(s.storage_dir)
        else:
            raise ValueError(f"STORAGE_BACKEND must be local or s3, not {s.storage_backend!r}")
    return _storage


def set_storage(s: Storage | None) -> None:
    """Tests only."""
    global _storage
    _storage = s
