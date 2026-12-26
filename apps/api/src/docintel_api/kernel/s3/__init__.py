"""S3 kernel — boto3 client wrapper + presigning helpers.

Per MTS §3.1 and Phase 6 (Engineering Blueprint).
"""

from docintel_api.kernel.s3.client import (
    S3Client,
    close_s3_client,
    get_s3_client,
    reset_s3_client,
)

__all__ = [
    "S3Client",
    "close_s3_client",
    "get_s3_client",
    "reset_s3_client",
]