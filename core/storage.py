"""Where finished video files live. The catalog only stores the *key* (relative path); the app prepends `videoBase`.
Switching host later = change STORAGE/S3_* and the app's videoBase. No code changes."""
import mimetypes
import os
import shutil


class NoStorage:
    enabled = False

    def exists(self, key):
        return False

    def put(self, key, path):
        raise RuntimeError("storage disabled")


class LocalDriver:
    """Dry runs and tests (also handy to inspect results before uploading anywhere)."""
    enabled = True

    def __init__(self, root):
        self.root = root

    def _p(self, key):
        return os.path.join(self.root, *key.split("/"))

    def exists(self, key):
        return os.path.exists(self._p(key))

    def put(self, key, path):
        os.makedirs(os.path.dirname(self._p(key)), exist_ok=True)
        shutil.copyfile(path, self._p(key))


class S3Driver:
    """Any S3-compatible service: Cloudflare R2, Backblaze B2, MinIO on a future VPS..."""
    enabled = True

    def __init__(self, endpoint, bucket, key, secret, region="auto"):
        import boto3
        self.bucket = bucket
        self.c = boto3.client("s3", endpoint_url=endpoint or None, aws_access_key_id=key, aws_secret_access_key=secret, region_name=region)

    def exists(self, key):
        from botocore.exceptions import ClientError
        try:
            self.c.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def put(self, key, path):
        ctype = mimetypes.guess_type(path)[0] or "video/mp4"
        self.c.upload_file(path, self.bucket, key, ExtraArgs={"ContentType": ctype, "CacheControl": "public, max-age=31536000"})


def make_storage(s):
    if s.storage == "s3":
        return S3Driver(s.s3_endpoint, s.s3_bucket, s.s3_key, s.s3_secret, s.s3_region)
    if s.storage == "local":
        return LocalDriver(s.local_dir)
    return NoStorage()
