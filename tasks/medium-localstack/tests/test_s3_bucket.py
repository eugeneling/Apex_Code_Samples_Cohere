import json
import os
import shutil
import subprocess
from pathlib import Path

import boto3
import pytest
from botocore.config import Config


BUCKET_NAME = os.getenv("BUCKET_NAME", "medium-bucket")


def _find_solution_dir() -> list[Path]:
    # 1) Honor explicit env if provided
    env_dir = os.getenv("SOLUTION_DIR", "/testbed")
    if env_dir:
        p = Path(env_dir)
        if p.exists():
            return [p]

    # 2) Typical container mount
    container_dir = Path("/app/testbed")
    if container_dir.exists():
        return [container_dir]

    # 3) Relative to this test file in the repo
    test_dir = Path(__file__).resolve().parent
    repo_dir_candidate = test_dir.parent / "solution"
    if repo_dir_candidate.exists():
        return [repo_dir_candidate]

    # 4) Fallback to the task's solution path from repo root
    repo_root_candidate = test_dir.parent.parent / "solution"
    if repo_root_candidate.exists():
        return [repo_root_candidate]

    return [container_dir]  # last resort (may not exist; we handle below)


def _require_terraform():
    tf = shutil.which("terraform")
    if not tf:
        pytest.skip("terraform is not available on PATH")
    return tf


def _terraform_plan_json(solution_dir: Path) -> dict:
    env = os.environ.copy()
    env.setdefault("TF_IN_AUTOMATION", "1")
    # Point provider to LocalStack if running outside compose
    env.setdefault("TF_VAR_aws_endpoint", os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566"))

    # Ensure we work inside the module directory
    tfplan_path = solution_dir / "tfplan"

    # Init
    subprocess.run(
        ["terraform", "init", "-input=false", "-no-color", "-reconfigure"],
        cwd=str(solution_dir),
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    # Plan (NO APPLY)
    subprocess.run(
        [
            "terraform",
            "plan",
            "-input=false",
            "-no-color",
            "-lock=false",
            "-refresh=false",
            f"-out={tfplan_path.name}",
        ],
        cwd=str(solution_dir),
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    # Show as JSON
    show = subprocess.run(
        ["terraform", "show", "-json", tfplan_path.name],
        cwd=str(solution_dir),
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    try:
        return json.loads(show.stdout)
    finally:
        # Best-effort cleanup
        try:
            tfplan_path.unlink(missing_ok=True)  # type: ignore[arg-type]
        except Exception:
            pass


def _iter_all_resources(module: dict):
    if not module:
        return
    for r in module.get("resources", []) or []:
        yield r
    for child in module.get("child_modules", []) or []:
        yield from _iter_all_resources(child)


def test_s3_bucket_in_terraform_plan():
    """Test that Terraform plan includes the S3 bucket."""
    _require_terraform()

    candidates = _find_solution_dir()
    existing_dirs = [p for p in candidates if p.exists()]
    if not existing_dirs:
        pytest.skip(f"no solution dirs found in candidates: {candidates}")

    found = False
    last_plan_error = None
    for solution_dir in existing_dirs:
        try:
            plan = _terraform_plan_json(solution_dir)
        except Exception as e:
            last_plan_error = e
            continue
        root = (plan or {}).get("planned_values", {}).get("root_module", {})
        for res in _iter_all_resources(root):
            if res.get("type") == "aws_s3_bucket":
                values = res.get("values", {}) or {}
                if values.get("bucket") == BUCKET_NAME:
                    found = True
                    break
        if found:
            break

    assert found, (
        f"S3 bucket '{BUCKET_NAME}' not present in Terraform plan "
        f"(checked: {existing_dirs}; last_plan_error={last_plan_error})"
    )


def test_s3_bucket_exists_api():
    """Test that the S3 bucket exists via the LocalStack API."""
    endpoint = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
    region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    access_key = os.getenv("AWS_ACCESS_KEY_ID", "test")
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "test")

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(s3={"addressing_style": "path"}),
    )

    resp = s3.list_buckets()
    names = {b.get("Name") for b in resp.get("Buckets", [])}

    assert (
        BUCKET_NAME in names
    ), f"S3 bucket '{BUCKET_NAME}' not found via API at {endpoint}"


def test_csv_files_uploaded_to_s3():
    """Test that all 10 CSV files are uploaded to the S3 bucket."""
    endpoint = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
    region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    access_key = os.getenv("AWS_ACCESS_KEY_ID", "test")
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "test")

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(s3={"addressing_style": "path"}),
    )

    # List all objects in the bucket
    try:
        resp = s3.list_objects_v2(Bucket=BUCKET_NAME)
    except Exception as e:
        pytest.fail(f"Failed to list objects in bucket '{BUCKET_NAME}': {e}")

    # Extract object keys
    objects = resp.get("Contents", [])
    object_keys = {obj.get("Key") for obj in objects}

    # Check for all 10 CSV files
    expected_files = {f"user-{i}.csv" for i in range(1, 11)}
    missing_files = expected_files - object_keys

    assert not missing_files, (
        f"Missing {len(missing_files)} CSV files in S3 bucket '{BUCKET_NAME}': "
        f"{sorted(list(missing_files))}"
    )

    # Verify we have exactly 10 files
    csv_files_in_bucket = {key for key in object_keys if key.startswith("user-") and key.endswith(".csv")}
    assert len(csv_files_in_bucket) == 10, (
        f"Expected 10 CSV files in bucket, found {len(csv_files_in_bucket)}"
    )
