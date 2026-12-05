import urllib.request
import uuid

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage import BlobStorage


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


@pytest.fixture
def fresh_bucket(raw_client, monkeypatch):
    name = f"recruiting-t22-{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("S3_BUCKET", name)
    yield name
    try:
        raw_client.delete_bucket(Bucket=name)
    except ClientError:
        pass


def _bucket_exists(raw_client, name):
    try:
        raw_client.head_bucket(Bucket=name)
    except ClientError:
        return False
    return True


def test_app_startup_creates_the_bucket_when_enabled(
    raw_client, fresh_bucket, monkeypatch
):
    monkeypatch.setenv("S3_CREATE_BUCKET", "true")
    assert not _bucket_exists(raw_client, fresh_bucket)

    with TestClient(create_app()):
        assert _bucket_exists(raw_client, fresh_bucket)


def test_app_startup_leaves_the_bucket_alone_when_disabled(
    raw_client, fresh_bucket, monkeypatch
):
    monkeypatch.setenv("S3_CREATE_BUCKET", "false")

    with TestClient(create_app()):
        pass

    assert not _bucket_exists(raw_client, fresh_bucket)
