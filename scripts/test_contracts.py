"""S03. Compare the published v1 API with the complete panel and exercise real exchanges."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from jsonpointer import resolve_pointer
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate
import pytest
import yaml

from app.gateway import gateway
from app.site import panel
from packages.contracts.pydantic import CasesEventV1, ReviewsLabelingTaskV1, api
from review_api.outbox import dispatch
from review_api.store import Store

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "docs/packages/contracts"
BACKEND = ROOT / "src/individual/BECode/BE_Daev_Sprint3"
BROKER = ROOT / "src/individual/DQCode/DQ_Zatsepina_Sprint3/message_broker"
PREFIX = "/api/v1"
TARGET = {
    ("get", "/session/me"), ("get", "/reports"), ("post", "/devices"),
    ("get", "/dictionaries/{kind}"), ("post", "/dictionaries/{kind}"),
    ("put", "/admin/strategies"),
}
FORMATS = FormatChecker()


def expand(node, spec):
    if isinstance(node, dict):
        if "$ref" in node:
            assert node["$ref"].startswith("#/")
            assert len(node) == 1
            return expand(resolve_pointer(spec, node["$ref"][1:]), spec)
        return {key: expand(value, spec) for key, value in node.items()}
    if isinstance(node, list):
        return [expand(item, spec) for item in node]
    return node


def wire(node):
    """Titles and prose are not wire constraints. Keep fields literally named 'title'."""
    if isinstance(node, dict):
        return {key: wire(value) for key, value in node.items()
                if not (key in ("title", "summary", "description") and isinstance(value, str))
                and key not in ("x-roles", "x-gateway", "x-target-operation", "x-availability")}
    if isinstance(node, list):
        return [wire(item) for item in node]
    return node


def operations(spec):
    return {(method, path): op for path, methods in spec["paths"].items()
            for method, op in methods.items() if method != "parameters"}


def compare(spec, actual):
    assert spec["openapi"] == actual["openapi"] == "3.1.0"
    assert spec["info"]["version"] == actual["info"]["version"] == "1.0.0"
    assert spec["servers"] == [{"url": PREFIX}]
    assert not spec.get("security") and not actual.get("security")
    for doc in (spec, actual):
        ids = [op["operationId"] for op in operations(doc).values()]
        assert len(set(ids)) == len(ids)
    assert not any(path.startswith(PREFIX) for path in spec["paths"])
    assert all(path.startswith(PREFIX + "/") for path in actual["paths"])
    assert {key for key, op in operations(spec).items() if op["x-availability"] == "target"} == TARGET
    assert {key for key, op in operations(spec).items() if "x-target-operation" in op} == {
        ("get", "/analytics/dashboard"), ("get", "/cases"), ("get", "/cases/{case_id}"),
        ("patch", "/cases/{case_id}/status"),
    }
    # Compare expanded schemas to allow shared response references instead of inlining.
    # Preserve parameter types, nulls, constraints, security, response codes and headers.
    published = expand(spec, spec)
    runtime = expand(actual, actual)
    assert wire(published["components"]["securitySchemes"]["HTTPBearer"]) == wire(
        runtime["components"]["securitySchemes"]["HTTPBearer"])
    expected = {(method, PREFIX + path): op for (method, path), op in operations(published).items()
                if (method, path) not in TARGET}
    for key in TARGET:
        assert operations(published)[key]["security"] == [{"bearerAuth": []}]
    assert expected.keys() == operations(runtime).keys()
    for key, op in expected.items():
        assert op["x-availability"] in {"mvp", "demo", "internal"}
        assert "parameters" not in published["paths"][key[1][len(PREFIX):]]
        assert wire(op) == wire(operations(runtime)[key]), key


@pytest.fixture(scope="module")
def published():
    source = PACKAGE / "openapi/api.v1.yaml"
    assert source.read_bytes() == (BACKEND / source.name).read_bytes()
    doc = yaml.safe_load(source.read_bytes())
    validate(doc)
    return doc


@pytest.fixture
def store(tmp_path, monkeypatch):
    # Contract tests do not require a built UI or any inference models.
    monkeypatch.setattr("app.site.WEB_DIST", tmp_path)
    return Store(tmp_path / "panel.sqlite")


def test_schema_and_negative_controls(published, store):
    actual = panel(store).openapi()
    compare(published, actual)
    changed = deepcopy(published)
    del changed["paths"]["/cases/{case_id}/status"]["patch"]["responses"]["409"]
    with pytest.raises(AssertionError):
        compare(changed, actual)
    changed = deepcopy(published)
    changed["components"]["schemas"]["Change"]["required"].remove("owner")
    with pytest.raises(AssertionError):
        compare(changed, actual)


def test_gateway(published):
    origin = "https://panel.example.test"
    password = str(uuid4())
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={}))
    with TestClient(gateway(password, origin, transport), base_url=origin) as client:
        client.headers["Origin"] = origin
        assert client.get(PREFIX + "/cases").status_code == 401
        assert client.post("/enter", data={"password": password}, follow_redirects=False).status_code == 303
        for (method, path), op in operations(published).items():
            url = path.format(job_id=uuid4(), case_id=uuid4(), topic_id=102, batch_id=uuid4(),
                              direction="cards", kind="owners")
            assert op["x-gateway"] == (op["x-availability"] in ("demo", "mvp"))
            response = client.request(method, PREFIX + url)
            assert response.status_code == (200 if op["x-gateway"] else 404), (method, path)


def check_event(queue, body, model):
    filename = queue + ".v1.json"
    schema = json.loads((PACKAGE / "events" / filename).read_bytes())
    assert schema == json.loads((BROKER / "schemas" / filename).read_bytes())
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FORMATS)
    validator.validate(body)
    assert not validator.is_valid(body | {"review_id": "invalid"})
    assert not validator.is_valid(body | {"unknown": "invalid"})
    model.model_validate(body)


def test_exchanges(published, store):
    ops = operations(expand(published, published))
    seen = set()
    sessions = {}
    params = {}
    with TestClient(panel(store)) as client:
        def call(method, path, status=200, *, role=None, body=None, query=None):
            op = ops[method, path]
            headers = sessions.get(role, {})
            if status < 400:
                if body is not None:
                    schema = op["requestBody"]["content"]["application/json"]["schema"]
                    Draft202012Validator(schema, format_checker=FORMATS).validate(body)
                if "security" in op:
                    assert role in op["x-roles"]
                seen.add((method, path))
            response = client.request(method, PREFIX + path.format(**params),
                                      json=body, params=query, headers=headers)
            assert response.status_code == status, (method, path, response.status_code)
            expected = op["responses"][str(status)]
            for key, rule in expected.get("headers", {}).items():
                Draft202012Validator(rule["schema"]).validate(response.headers[key])
            if status == 204:
                assert not response.content
                return
            assert response.headers["content-type"].split(";")[0] == "application/json"
            schema = expected["content"]["application/json"]["schema"]
            Draft202012Validator(schema, format_checker=FORMATS).validate(response.json())
            return response.json()

        session = "/demo/session"
        analyst, admin, owner, head = "cx_analyst", "admin", "product_owner", "head_of_direction"
        roles = {analyst, admin, owner, head}
        for role in sorted(roles):
            profile = {"role": role}
            if role in (owner, head):
                profile["direction"] = "cards"
            grant = call("post", session, body=profile)
            sessions[role] = {"Authorization": "Bearer " + grant["access_token"]}
        # Test all protected operations anonymously and under all four actual
        # profiles. Use a missing entity or a stale command to avoid mutation.
        params.update(case_id=str(uuid4()), batch_id=str(uuid4()), job_id=str(uuid4()),
                      topic_id=102, direction="cards")
        probes = {
            ("post", "/feedback/batches"): {"reviews": [{
                "external_id": "id", "text": "     ", "rating": 3,
                "published_at": "2026-12-01T10:00:00Z",
            }]},
            ("patch", "/cases/{case_id}/status"): dict(
                role=owner, owner="demo-cards", direction="cards", expected_version=1,
                to_status="in_progress",
            ),
            ("put", "/routing/topics/{topic_id}"): dict(direction="cards", auto_create_case=True),
            ("put", "/routing/directions/{direction}/owner"): {"owner_id": "demo-cards"},
        }
        for (method, endpoint), op in ops.items():
            if (method, endpoint) in TARGET:
                continue
            assert bool(op.get("security")) == bool(op.get("x-roles"))
            if not op.get("security"):
                continue
            url = PREFIX + endpoint.format(**params)
            body = probes.get((method, endpoint))
            call(method, endpoint, 401, body=body)
            if method == "delete":
                assert set(op["x-roles"]) == roles
                continue
            permitted = set()
            for role, headers in sessions.items():
                response = client.request(method, url, headers=headers, json=body)
                assert str(response.status_code) in op["responses"]
                if response.status_code not in (401, 403):
                    permitted.add(role)
            assert permitted == set(op["x-roles"]), endpoint
        call("post", session, 422, body={"role": owner})
        call("get", "/cases", 401)
        call("get", "/cases", 403, role=admin)
        call("get", "/cases", 403, role=owner, query={"direction": "branches"})
        call("get", "/cases", 422, role=owner, query={"limit": 501})
        call("get", "/panel/snapshot", 403, role=head)
        call("get", "/routing/topics", role=head)
        params.update(topic_id=102, direction="cards")
        call("put", "/routing/directions/{direction}/owner", role=admin, body={"owner_id": "demo-cards"})
        settings = dict(direction="cards", auto_create_case=True, reaction_hours=24)
        call("put", "/routing/topics/{topic_id}", 403, role=owner, body=settings)
        call("put", "/routing/topics/{topic_id}", 422, role=admin, body=settings | {"reaction_hours": 0})
        call("put", "/routing/topics/{topic_id}", role=admin, body=settings)

        # Legacy client and ML integration using single-review tasks.
        review = dict(review_id=str(uuid4()), text="Карта заблокирована", rating=1,
                      published_at="2026-12-01T10:00:00Z")
        task = review | {"source": "file_import"}
        call("post", "/labeling-tasks", 422, role=analyst, body={})
        job = call("post", "/labeling-tasks", 202, role=analyst, body=task)
        call("post", "/labeling-tasks", 409, role=analyst, body=task | {"rating": 2})
        assert job["status"] == "queued"
        events = []
        assert dispatch(store, events.append) == 1
        check_event("reviews.labeling", events[0], ReviewsLabelingTaskV1)
        path = "/jobs/{job_id}"
        params["job_id"] = job["job_id"]
        call("get", "/jobs", query={"limit": 1, "after": "", "status": "queued"})
        call("get", path)
        call("get", path + "/review")
        call("get", path + "/result", 409)
        fragment = dict(review_id=job["job_id"], fragment_id="f", start=0, end=len(task["text"]),
                        text=task["text"], sentiment="negative")
        call("put", path + "/fragments", body=[fragment])
        call("get", path + "/fragments")
        link = dict(fragment_id="f", topic_id="102", complaint_id=None)
        call("put", path + "/assignments", body=[link])
        call("get", path + "/assignments")
        call("get", path + "/result")
        call("get", "/panel/evidence/{job_id}", 403, role=head)
        assert call("get", "/panel/evidence/{job_id}", role=analyst) == {
            "fragments": [fragment], "assignments": [link],
        }
        event, = call("get", path + "/case-events")
        check_event("cases.events", event, CasesEventV1)
        params["case_id"] = event["case_id"]
        call("put", path + "/case-events/{case_id}/published")
        call("get", "/panel/snapshot", role=analyst)
        dates = dict(date_from="2026-12-01", date_to="2026-12-01", topic_id="102")
        call("get", "/analytics/dashboard", 422, query={"period": "2026-12", "topics": "102"})
        assert call("get", "/analytics/dashboard", query=dates)["selected"]["negative"] == 1
        call("get", "/analytics/unrouted-negatives", query=dates)
        card = "/cases/{case_id}"
        assert call("get", card, role=head)["due_at"] is None
        call("get", card, 403, role=analyst)
        row, = call("get", "/cases", role=owner, query={"escalated": False, "status": "new"})
        due = datetime.fromisoformat(row["created_at"]) + timedelta(hours=row["reaction_hours"])
        assert store.assign_case(row["case_id"], row["target_owner_id"], due)
        row = call("get", card, role=owner)
        cmd = dict(expected_version=row["version"], to_status="in_progress")
        call("patch", card + "/status", 422, role=owner, body=cmd)
        cmd.update(role=owner, owner=row["owner_id"], direction="cards")
        call("patch", card + "/status", 403, role=head, body=cmd)
        call("patch", card + "/status", 403, role=owner, body=cmd | {"direction": "branches"})
        saved = call("patch", card + "/status", role=owner, body=cmd)
        call("patch", card + "/status", 409, role=owner, body=cmd)
        assert saved == call("get", card, role=owner)
        assert api.CaseDetail.model_validate(saved).status == "in_progress"
        params["job_id"] = "missing"
        call("get", path, 404)
        params["job_id"] = "test-rest"
        call("post", "/reviews", 202, role=analyst, body=review | {"review_id": params["job_id"]})
        call("put", path + "/failure", body={"error": "test"})
        batch = {"reviews": [{"text": "Отзыв из файла", "rating": 2,
                              "published_at": review["published_at"], "external_id": "sample"}]}
        upload = "/feedback/batches"
        status_path = "/review-batches/{batch_id}"
        call("post", upload, 401, body=batch)
        call("post", upload, 403, role=admin, body=batch)
        marker = "sensitive@example.invalid"
        invalid = call("post", upload, 422, role=analyst, body={"reviews": [{"text": marker}]})
        assert marker not in json.dumps(invalid)
        invalid = call("post", session, 422, body={"role": analyst, marker: marker})
        assert marker not in json.dumps(invalid)
        for bad in (True, "2", 0):
            call("post", upload, 422, role=analyst,
                 body={"reviews": [batch["reviews"][0] | {"rating": bad}]})
        submitted = call("post", upload, 202, role=analyst, body=batch)
        assert api.BatchReport.model_validate(submitted).accepted == 1
        assert submitted == call("post", upload, 202, role=analyst, body=batch)
        params["batch_id"] = str(uuid4())
        call("get", status_path, 404, role=analyst)
        params["batch_id"] = submitted["batch_id"]
        call("get", status_path, 403, role=head)
        progress = api.BatchStatusDto.model_validate(call("get", status_path, role=analyst))
        assert progress.state == "queued"
        for role in sorted(roles):
            call("delete", session, 204, role=role)
        call("get", card, 401, role=owner)
    assert seen == ops.keys() - TARGET
