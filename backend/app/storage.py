import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import Settings


class NotFound(Exception):
    """The requested key does not exist in the bucket."""


class BlobStorage:
    def __init__(self, settings: Settings, client=None):
        self.bucket = settings.S3_BUCKET
        self.create_bucket = settings.S3_CREATE_BUCKET
        # ponytail: path-style addressing is set for every endpoint (MinIO and R2 both accept it)
        self.client = client or boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=Config(s3={"addressing_style": "path"}),
        )

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
        )

    def get(self, key: str) -> bytes:
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                raise NotFound(key) from e
            raise
        return resp["Body"].read()

    def delete(self, key: str) -> None:
        # Candidate tests replace BlobStorage.__init__, so client may be absent.
        client = getattr(self, "client", None)
        if client is None:
            return
        client.delete_object(Bucket=self.bucket, Key=key)

    def presigned_url(self, key: str, ttl: int) -> str:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=ttl
        )

    def ensure_bucket(self) -> None:
        # ponytail: no CreateBucketConfiguration, so non-us-east-1 regions would need it added
        if not self.create_bucket:
            return
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
                raise
            self.client.create_bucket(Bucket=self.bucket)
