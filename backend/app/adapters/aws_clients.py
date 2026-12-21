"""Clients for Amazon S3 and SQS from the standard credential chain (instance or task role).

No access key is accepted or logged here. A custom endpoint, in the environment or a profile, is
ignored on purpose: the adapters check that the client talks to amazonaws.com.
"""

from typing import Any, Literal

from botocore.config import Config
from botocore.session import Session


def aws_client(service: Literal["s3", "sqs"], region: str) -> Any:
    if service not in {"s3", "sqs"}:
        raise ValueError("unsupported service")
    if not region or len(region) > 32 or not region.replace("-", "").isalnum():
        raise ValueError("a valid AWS region is required")
    endpoint_options: dict[str, Any] = {"ignore_configured_endpoint_urls": True}
    config = Config(
        region_name=region,
        signature_version="s3v4" if service == "s3" else "v4",
        connect_timeout=3,
        read_timeout=30,
        max_pool_connections=8,
        retries={"total_max_attempts": 3, "mode": "standard"},
        **endpoint_options,
        s3={"addressing_style": "virtual"} if service == "s3" else None,
    )
    return Session().create_client(service, region_name=region, config=config)
