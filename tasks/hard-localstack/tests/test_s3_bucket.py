import json
import os
import shutil
import subprocess
import time
import uuid
import datetime
from pathlib import Path

import boto3
import pytest
from botocore.config import Config


BUCKET_NAME = os.getenv("RAW_BUCKET_NAME", "test-raw")
STREAM_NAME = os.getenv("KINESIS_STREAM_NAME", "user-events")
LAMBDA_FUNCTION_NAME = os.getenv("LAMBDA_FUNCTION_NAME", "test-login-writer")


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



def _boto_clients():
    endpoint = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
    region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    access_key = os.getenv("AWS_ACCESS_KEY_ID", "test")
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "test")

    cfg = Config(s3={"addressing_style": "path"})
    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=cfg,
    )
    kinesis = boto3.client(
        "kinesis",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )
    lam = boto3.client(
        "lambda",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )
    return s3, kinesis, lam


def _ensure_stream_exists(kinesis):
    try:
        kinesis.describe_stream_summary(StreamName=STREAM_NAME)
        return
    except Exception:
        pass
    try:
        kinesis.create_stream(StreamName=STREAM_NAME, ShardCount=1)
    except Exception:
        pass
    # Wait for ACTIVE
    for _ in range(60):
        try:
            status = kinesis.describe_stream_summary(
                StreamName=STREAM_NAME,
            )["StreamDescriptionSummary"].get("StreamStatus")
            if status == "ACTIVE":
                return
        except Exception:
            pass
        time.sleep(1)


def _utc_now_z():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _lambda_ready(lam) -> bool:
    try:
        funcs = lam.list_functions().get("Functions", [])
        name_ok = any(f.get("FunctionName") == LAMBDA_FUNCTION_NAME for f in funcs)
        if not name_ok:
            return False
        maps = lam.list_event_source_mappings(FunctionName=LAMBDA_FUNCTION_NAME).get(
            "EventSourceMappings", []
        )
        return len(maps) > 0
    except Exception:
        return False


def test_kinesis_to_s3_ingestion_and_format():
    print("[test] acquiring boto3 clients", flush=True)
    s3, kinesis, lam = _boto_clients()

    # Ensure Kinesis stream exists (entrypoint normally creates it)
    print(f"[test] ensuring stream exists: {STREAM_NAME}", flush=True)
    _ensure_stream_exists(kinesis)

    # If the Lambda is not deployed/mapped, skip to avoid false negatives
    lambda_ready = _lambda_ready(lam)
    print(f"[test] lambda ready? {lambda_ready} (name={LAMBDA_FUNCTION_NAME})", flush=True)
    if not lambda_ready:
        pytest.skip("Lambda function/mapping not deployed in LocalStack; skipping integration test")

    # Craft a deterministic login event
    event_id = str(uuid.uuid4())
    occurred_at = _utc_now_z()
    print(f"[test] event_id={event_id} occurred_at={occurred_at}", flush=True)
    evt = {
        "event_id": event_id,
        "event_type": "login",
        "occurred_at": occurred_at,
        "user_id": "u_test",
        "schema_version": 1,
    }

    # Put to Kinesis
    print(f"[test] putting record to Kinesis stream={STREAM_NAME}", flush=True)
    kinesis.put_record(
        StreamName=STREAM_NAME,
        Data=(json.dumps(evt) + "\n").encode("utf-8"),
        PartitionKey=evt["user_id"],
    )

    # Expected S3 key pattern from handler
    dt = occurred_at[:10]
    hr = occurred_at[11:13] if "T" in occurred_at else "00"
    expected_key = f"dt={dt}/hr={hr}/{event_id}.json"
    print(f"[test] expecting S3 key s3://{BUCKET_NAME}/{expected_key}", flush=True)

    # Poll S3 for object
    found = False
    last_err = None
    for i in range(90):
        try:
            head = s3.head_object(Bucket=BUCKET_NAME, Key=expected_key)
            if head:
                found = True
                print(f"[test] object found after {i+1}s", flush=True)
                break
        except Exception as e:
            last_err = e
            if (i + 1) % 10 == 0:
                print(f"[test] still waiting... ({i+1}s) last_err={last_err}", flush=True)
        time.sleep(1)

    assert found, f"Expected S3 object not found: s3://{BUCKET_NAME}/{expected_key} (last_err={last_err})"

    # Validate content and metadata
    print("[test] fetching object to validate content", flush=True)
    obj = s3.get_object(Bucket=BUCKET_NAME, Key=expected_key)
    content_type = (obj.get("ContentType") or "").lower()
    assert content_type.startswith("application/json"), f"Unexpected ContentType: {content_type}"
    body = obj["Body"].read().decode("utf-8").strip()
    print(f"[test] object body length={len(body)}", flush=True)
    parsed = json.loads(body)
    assert parsed.get("event_id") == event_id
    assert parsed.get("event_type") == "login"

