"""
CloudBridge — optional S3 sync for healed files.

boto3 is NOT required. If it is not installed the bridge logs a warning
and all upload calls return False gracefully.
"""

from pathlib import Path
from monitor.tracker import sentinel

try:
    import boto3 as _boto3
    _BOTO3_AVAILABLE = True
except ImportError:
    _boto3 = None
    _BOTO3_AVAILABLE = False


class CloudBridge:
    def __init__(self, bucket_name="autonomous-heals-log"):
        self.bucket = bucket_name
        if _BOTO3_AVAILABLE:
            try:
                self.s3 = _boto3.client("s3")
            except Exception as e:
                sentinel.framework_log.warning(f"CLOUD: boto3 client init failed: {e}")
                self.s3 = None
        else:
            self.s3 = None
            sentinel.framework_log.warning(
                "CLOUD: boto3 not installed — S3 sync disabled. "
                "Install with: pip install boto3"
            )

    def upload_fix(self, file_path_rel, version_id: str) -> bool:
        """Uploads a healed file to S3. No-op if boto3 is unavailable."""
        if not self.s3:
            sentinel.framework_log.warning("CLOUD: S3 sync skipped (boto3 unavailable).")
            return False
        try:
            full_path = Path(sentinel.project_root) / file_path_rel
            s3_key = f"deployments/{version_id}/{Path(str(file_path_rel)).name}"
            self.s3.upload_file(str(full_path), self.bucket, s3_key)
            sentinel.framework_log.info(f"CLOUD: Uploaded → s3://{self.bucket}/{s3_key}")
            return True
        except Exception as e:
            sentinel.framework_log.warning(f"CLOUD: Upload failed: {e}")
            return False


# Replace bucket name with your actual S3 bucket when deploying to AWS.
cloud_bridge = CloudBridge(bucket_name="your-actual-bucket-name")
