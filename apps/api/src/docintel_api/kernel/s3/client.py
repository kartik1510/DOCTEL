"""S3 client wrapper — sync + async interfaces via aioboto3.

Per MTS §3.1 and Phase 6.
"""

from __future__ import annotations

from typing import Any

import aioboto3
import boto3
from botocore.config import Config

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import Settings, get_settings

logger = get_logger(__name__)


class S3Client:
    """Boto3 + aioboto3 client wrappers."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # Sync client (for scripts, Celery workers).
        self._sync = boto3.client(
            "s3",
            region_name=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if settings.s3_force_path_style else "auto"},
            ),
        )
        # Async session (for FastAPI).
        self._async_session = aioboto3.Session()

    def sync_client(self) -> Any:
        return self._sync

    def async_client(self) -> Any:
        return self._async_session.client(
            "s3",
            region_name=self._settings.s3_region,
            endpoint_url=self._settings.s3_endpoint_url,
            aws_access_key_id=self._settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=self._settings.s3_secret_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if self._settings.s3_force_path_style else "auto"},
            ),
        )

    def presign_put(self, bucket: str, key: str, *, ttl_seconds: int = 900) -> str:
        """Generate a presigned URL for a PUT request (15 min default TTL).

        Uses `s3_public_endpoint_url` (when set) so the URL is reachable
        from the consumer — typically the browser. Falls back to
        `s3_endpoint_url` for server-side use.
        """
        return self._presign(
            "put_object",
            bucket=bucket,
            key=key,
            ttl_seconds=ttl_seconds,
        )

    def presign_get(self, bucket: str, key: str, *, ttl_seconds: int = 900) -> str:
        """Generate a presigned URL for a GET request.

        Uses `s3_public_endpoint_url` (when set) so the URL is reachable
        from the consumer — typically the browser. Falls back to
        `s3_endpoint_url` for server-side use.
        """
        return self._presign(
            "get_object",
            bucket=bucket,
            key=key,
            ttl_seconds=ttl_seconds,
        )

    def _presign(self, method: str, *, bucket: str, key: str, ttl_seconds: int) -> str:
        public_endpoint = (
            self._settings.s3_public_endpoint_url or self._settings.s3_endpoint_url
        )
        if public_endpoint and public_endpoint != self._settings.s3_endpoint_url:
            # Build a one-off client so the generated URL embeds the
            # browser-reachable host instead of the internal Docker one.
            public_client = boto3.client(
                "s3",
                region_name=self._settings.s3_region,
                endpoint_url=public_endpoint,
                aws_access_key_id=self._settings.s3_access_key.get_secret_value(),
                aws_secret_access_key=self._settings.s3_secret_key.get_secret_value(),
                config=Config(
                    signature_version="s3v4",
                    s3={
                        "addressing_style": (
                            "path" if self._settings.s3_force_path_style else "auto"
                        )
                    },
                ),
            )
            return public_client.generate_presigned_url(
                method,
                Params={"Bucket": bucket, "Key": key},
                ExpiresIn=ttl_seconds,
            )
        return self._sync.generate_presigned_url(
            method,
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=ttl_seconds,
        )


_client: S3Client | None = None


def get_s3_client() -> S3Client:
    global _client
    if _client is None:
        _client = S3Client(get_settings())
    return _client


async def close_s3_client() -> None:
    global _client
    _client = None


def reset_s3_client() -> None:
    global _client
    _client = None