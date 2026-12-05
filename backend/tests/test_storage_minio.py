import urllib.request
import uuid

import boto3
import pytest
from app.storage import BlobStorage
from botocore.config import Config

from app.config import Settings


@pytest.fixture(scope="session")
def settings():
    return Settings()


@pytest.fixture(scope="session")
def bucket_name():
    """Unique bucket per test session so parallel runs never collide; dropped at teardown."""
    return f"recruiting-test-{uuid.uuid4().hex[:12]}"


@pytest.fixture(scope="session")
def raw_client(settings):
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


@pytest.fixture(scope="session")
def bucket(raw_client, bucket_name):
    raw_client.create_bucket(Bucket=bucket_name)
    yield bucket_name
    for obj in raw_client.list_objects_v2(Bucket=bucket_name).get("Contents", []):
        raw_client.delete_object(Bucket=bucket_name, Key=obj["Key"])
    raw_client.delete_bucket(Bucket=bucket_name)


@pytest.fixture
def storage(settings, bucket):
    return BlobStorage(settings.model_copy(update={"S3_BUCKET": bucket}))


def test_put_get_and_presigned_url_round_trip_on_minio(storage):
    payload = b"\x00\x01binary cv bytes\xff"
    storage.put("cv/roundtrip.pdf", payload, "application/pdf")

    assert storage.get("cv/roundtrip.pdf") == payload

    with urllib.request.urlopen(storage.presigned_url("cv/roundtrip.pdf", 60)) as resp:
        assert resp.status == 200
        assert resp.read() == payload
