import json, base64, uuid, datetime
import boto3

S3_BUCKET = "test-raw"

s3 = boto3.client("s3")

def utc_now_z():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")

def put_raw_to_s3(evt):
    occurred = evt.get("occurred_at") or utc_now_z()
    dt, hr = occurred[:10], (occurred[11:13] if "T" in occurred else "00")
    key = f"dt={dt}/hr={hr}/{evt['event_id']}.json"
    s3.put_object(Bucket=S3_BUCKET, Key=key, Body=(json.dumps(evt) + "\n").encode("utf-8"), ContentType="application/json")
    return key

def handler(event, _ctx):
    ok, bad = 0, 0

    for rec in event.get("Records", []):
        try:
            raw = base64.b64decode(rec["kinesis"]["data"]).decode("utf-8")
            e = json.loads(raw)

            if e.get("event_type") != "login":
                continue  # ignore non-login

            e.setdefault("event_id", str(uuid.uuid4()))
            e.setdefault("occurred_at", utc_now_z())

            put_raw_to_s3(e)
            ok += 1
        except Exception as ex:
            bad += 1
            print(f"[ERROR] {ex}")

    return {"ok": ok, "failed": bad}
