import pytest
from botocore.exceptions import ClientError

from app.config import Settings
from app.storage import BlobStorage, NotFound


class FakeS3:
    """In-memory stand-in for a boto3 S3 client; only the calls BlobStorage makes."""

    def __init__(self, buckets=()):
        self.buckets = set(buckets)
        self.objects = {}
        self.created = []
        self.presign_calls = []

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = (Body, ContentType)

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject"
            )
        body, _ = self.objects[(Bucket, Key)]
        return {"Body": _Body(body)}

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        self.presign_calls.append((ClientMethod, Params, ExpiresIn))
        return (
            f"https://fake.test/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"
        )

    def head_bucket(self, Bucket):
        if Bucket not in self.buckets:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )

    def create_bucket(self, Bucket):
        self.buckets.add(Bucket)
        self.created.append(Bucket)

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        self.deleted_keys = getattr(self, "deleted_keys", [])
        self.deleted_keys.append(Key)


class _Body:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


def make_storage(client, create_bucket=False):
    settings = Settings(
        S3_BUCKET="docs",
        S3_ENDPOINT_URL="http://storage.test",
        S3_ACCESS_KEY="k",
        S3_SECRET_KEY="s",
        S3_REGION="eu-west-1",
        S3_CREATE_BUCKET=create_bucket,
    )
    return BlobStorage(settings, client=client)


def test_put_then_get_returns_identical_bytes():
    client = FakeS3(buckets={"docs"})
    storage = make_storage(client)
    payload = bytes(range(256))

    storage.put("cv/1.pdf", payload, "application/pdf")

    assert storage.get("cv/1.pdf") == payload


def test_get_missing_key_raises_not_found():
    storage = make_storage(FakeS3(buckets={"docs"}))

    with pytest.raises(NotFound):
        storage.get("nope")


def test_presigned_url_is_signed_for_key_with_requested_ttl():
    client = FakeS3(buckets={"docs"})
    storage = make_storage(client)

    url = storage.presigned_url("cv/1.pdf", 300)

    assert url == "https://fake.test/docs/cv/1.pdf?expires=300"
    assert client.presign_calls == [
        ("get_object", {"Bucket": "docs", "Key": "cv/1.pdf"}, 300)
    ]


def test_ensure_bucket_creates_missing_bucket_when_flag_on():
    client = FakeS3()

    make_storage(client, create_bucket=True).ensure_bucket()

    assert client.created == ["docs"]


def test_ensure_bucket_is_noop_when_flag_off():
    client = FakeS3()

    make_storage(client, create_bucket=False).ensure_bucket()

    assert client.created == []


def test_ensure_bucket_leaves_existing_bucket_alone():
    client = FakeS3(buckets={"docs"})

    make_storage(client, create_bucket=True).ensure_bucket()

    assert client.created == []


# Step 5: BlobStorage.delete(key)


def test_delete_calls_delete_object_and_removes_key():
    """BlobStorage.delete(key) calls client.delete_object and the key is no longer gettable."""
    client = FakeS3(buckets={"docs"})
    s = make_storage(client)
    s.put("cv/abc.pdf", b"data", "application/pdf")

    s.delete("cv/abc.pdf")

    assert "cv/abc.pdf" in client.deleted_keys
    with pytest.raises(NotFound):
        s.get("cv/abc.pdf")


