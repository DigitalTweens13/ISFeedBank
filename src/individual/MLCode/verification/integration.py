"""Exercise the actual FastAPI ASGI routes and the CSV command on a temporary database."""

import csv
import json
import os
import socket
import time
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def exercise(base_url, fixtures, missing_rating):
    def request(method, path, status=200, payload=None, query=""):
        url = base_url + (f"{path}?{query}" if query else path)
        data = json.dumps(payload).encode() if payload is not None else None
        req = Request(url, method=method, data=data, headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=5) as response:
                actual, body = response.status, response.read()
        except HTTPError as exc:
            with exc:
                actual, body = exc.code, exc.read()
        if actual != status:
            raise AssertionError((method, path, status, actual, body))
        return json.loads(body)

    def fixture(name):
        return json.loads((fixtures / f"{name}.json").read_text())

    api = "/api/v1"
    schema = request("GET", "/openapi.json")
    assert f"{api}/jobs/{{job_id}}/assignments" in schema["paths"]
    for review_id in missing_rating:
        review = request("GET", f"{api}/jobs/{review_id}/review")
        assert review["rating"] is None
        assert (request("POST", f"{api}/reviews", 202, review))["status"] == "queued"

    for prefix in ("", "previous-"):
        review = fixture(f"{prefix}review")
        job = request("POST", f"{api}/reviews", 202, review)
        assert job["status"] == "queued"
        url = f"{api}/jobs/{job['job_id']}"
        assert (request("GET", f"{url}/review"))["rating"] is None
        fragments = fixture(f"{prefix}fragments")
        assignments = fixture(f"{prefix}assignments")
        request("PUT", f"{url}/assignments", 409, assignments)
        assert (request("PUT", f"{url}/fragments", payload=fragments))["status"] == "awaiting_topics"
        assert request("GET", f"{url}/fragments") == fragments
        for records in (assignments, list(reversed(assignments))):
            assert (request("PUT", f"{url}/assignments", payload=records))["status"] == "completed"
        assert request("GET", f"{url}/assignments") == assignments
        assert (request("POST", f"{api}/reviews", 202, review))["status"] == "completed"

    analytics = request("GET", f"{api}/analytics/dashboard",
                              query="date_from=2026-06-20&date_to=2026-06-20&topic_id=transfers")
    assert analytics == fixture("analytics"), analytics
    return analytics


def run(source):
    backend = Path(__file__).resolve().parents[2] / "BECode"
    with source.open(encoding="utf-8-sig", newline="") as stream:
        first_rows = {}
        count = 0
        for row in csv.DictReader(stream):
            count += 1
            first_rows.setdefault(row["review_id"], row.get("rating"))
    missing_rating = [review_id for review_id, rating in first_rows.items() if not rating]
    if not missing_rating:
        raise ValueError("Functional integration run expects a review without rating")
    with tempfile.TemporaryDirectory() as directory:
        env = {**os.environ, "ISFEED_DB": str(Path(directory) / "probe.sqlite3")}
        imports = []
        for expected in (len(first_rows), 0):
            output = subprocess.check_output(
                [sys.executable, "-m", "review_api.import_csv", str(source)],
                cwd=backend, text=True, env=env,
            )
            result = json.loads(output)
            assert result == {"imported": expected, "duplicates": count - expected}
            imports.append(result)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            base_url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            fd = listener.fileno()
            with subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "review_api.app:app", "--fd", str(fd),
                 "--no-access-log"], cwd=backend, env=env, pass_fds=(fd,),
            ) as server:
                try:
                    deadline = time.monotonic() + 10
                    while True:
                        try:
                            with urlopen(f"{base_url}/openapi.json", timeout=1):
                                break
                        except (TimeoutError, URLError):
                            if server.poll() is not None or time.monotonic() >= deadline:
                                raise RuntimeError("Local REST server did not start")
                            time.sleep(0.1)
                    analytics = exercise(base_url, backend / "examples", missing_rating)
                finally:
                    server.terminate()
        return {
            "csv_rows": count, "imports": imports, "missing_rating_count": len(missing_rating),
            "openapi": True, "assignment_before_annotation_http": 409,
            "mixed_review": analytics,
        }


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]).resolve()), ensure_ascii=False))
