"""Exercise the live verification readers against the real API and local JWT issuer."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.testclient import httpx
from message_broker import build_feedback_broker
from message_broker.project_contracts import configure_project_contracts
from review_api.app import create_app
from review_api.store import Store
from verification.compare_worker import fingerprint
from verification.live_open import verify_open
from verification.live_api import VerificationAPI


class CaseAccessTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(directory) / "reviews.sqlite")
        self.client = self.enterContext(TestClient(create_app(self.store), base_url="http://test/api/v1/"))
        rid = str(uuid4())
        text = "Не могу погасить ипотеку. Приложение не работает."
        self.task = dict(review_id=rid, text=text, rating=5, source="api_batch",
                         published_at="2026-12-18T12:00:00+03:00")
        self.path = "jobs/" + rid
        self.client.post("labeling-tasks", json=self.task).raise_for_status()
        self.client.put(self.path + "/fragments", json=[dict(
            review_id=rid, fragment_id="f", start=0, end=len(text), text=text,
            sentiment="negative")]).raise_for_status()
        self.client.put(self.path + "/assignments", json=[
            dict(fragment_id="f", topic_id=t, complaint_id=None) for t in ("105", "108")
        ]).raise_for_status()
        self.events = self.client.get(self.path + "/case-events").raise_for_status().json()
        self.assertEqual({e["direction"] for e in self.events}, {"mortgage", "mobile_app"})

    def test_public_jobs_and_protected_cases(self):
        client = self.client
        card = "cases/" + self.events[0]["case_id"]
        self.assertEqual(client.get(self.path + "/result").status_code, 200)
        for path in ("cases?limit=500", card):
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(path, headers={"Authorization": "Bearer invalid"}).status_code, 401)
        grant = client.post("demo/session", json={"role": "cx_analyst"}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + grant["access_token"]}
        self.assertEqual(client.get(card, headers=headers).status_code, 403)
        self.assertEqual(client.delete("demo/session", headers=headers).status_code, 204)
        self.assertEqual(client.get("cases", headers=headers).status_code, 401)

    def test_open_replay_and_cards_use_scoped_sessions(self):
        broker = configure_project_contracts(build_feedback_broker())
        self.addCleanup(broker.shutdown)
        worker = broker.connect("labeling_worker").channel()
        bg = broker.connect("background_worker").channel()
        for event in self.events:
            worker.basic_publish("cases.events", event)
            self.client.put(self.path + "/case-events/" + event["case_id"] + "/published").raise_for_status()
        rid = self.task["review_id"]
        expected = dict(pairs_sha256=fingerprint({(rid, t): "negative" for t in (105, 108)}),
                        all={"predicted_negative_pairs": 2})

        grants = []

        def observe(response):
            request = response.request
            if request.method == "POST" and request.url.path.endswith("/demo/session"):
                response.read()
                grants.append((json.loads(request.content), response.json()["access_token"]))

        self.client.event_hooks["response"].append(observe)
        api = VerificationAPI(self.client)
        with patch.dict(os.environ), redirect_stdout(StringIO()) as output:
            os.environ.pop("ISFEED_OPEN_REFERENCE", None)
            report = verify_open(api, bg, {rid: self.task}, expected, self.store)
            self.assertEqual(report["assignments_bg"], 2)
            for event in self.events:
                detail = api.case(event["case_id"], event["direction"])
                self.assertEqual(detail["owner_id"], "demo-" + event["direction"])
                self.assertEqual(detail["version"], 2)
        self.assertEqual([profile for profile, _ in grants], [
            {"role": "cx_analyst"}, {"role": "cx_analyst"},
            *[{"role": "head_of_direction", "direction": e["direction"]} for e in self.events],
        ])
        self.assertNotIn("Authorization", self.client.headers)
        recorded = output.getvalue() + json.dumps(report)
        for _, token in grants:
            self.assertFalse(token in recorded, "Session token leaked to output")
            headers = {"Authorization": "Bearer " + token}
            self.assertEqual(self.client.get("cases", headers=headers).status_code, 401)

    def test_foreign_direction_hides_card(self):
        own, foreign = self.events
        grant = self.client.post("demo/session", json={
            "role": "head_of_direction", "direction": own["direction"]}).raise_for_status().json()
        headers = {"Authorization": "Bearer " + grant["access_token"]}
        self.assertEqual(self.client.get("cases/" + foreign["case_id"], headers=headers).status_code, 404)
        self.assertEqual(self.client.delete("demo/session", headers=headers).status_code, 204)

    def test_failed_card_read_revokes_its_session(self):
        own, foreign = self.events
        requests = []
        self.client.event_hooks["request"].append(requests.append)
        with self.assertRaises(httpx.HTTPStatusError) as error:
            VerificationAPI(self.client).case(foreign["case_id"], own["direction"])
        self.assertEqual(error.exception.response.status_code, 404)
        self.assertEqual([r.method for r in requests], ["POST", "GET", "DELETE"])
        token = requests[1].headers["Authorization"]
        self.assertTrue(requests[2].headers["Authorization"] == token)
        self.assertNotIn("Authorization", self.client.headers)
        self.assertEqual(self.client.get("cases", headers={"Authorization": token}).status_code, 401)
