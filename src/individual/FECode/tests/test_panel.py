from fastapi.testclient import TestClient

from app.site import panel
from review_api.store import Store
from services.backend.tests.test_api import complete, session_headers


def test_decisions_match_case_list(tmp_path):
    with TestClient(panel(Store(tmp_path / "panel.sqlite"))) as client:
        _, result = complete(client, [
            ("105", "Отказали в ипотеке"), ("108", "Не работает приложение"),
            ("104", "Банкомат не выдал деньги"), ("109", "Долго отвечают в чате")
        ])
        client.headers.update(session_headers(client,"cx_analyst"))
        review, = client.get("/api/v1/panel/snapshot").json()
        assert review["id"] == result["review_id"]
        cases = client.get("/api/v1/cases").json()
        assert len(cases) == 2
        assert {c["direction"]: c["preview"] for c in cases} == {
            "mortgage": "Отказали в ипотеке", "mobile_app": "Не работает приложение"
        }
        decisions = {d["topic_id"]: d for d in review["decisions"]}
        assert decisions["104"]["reason"] == "no_route"
        assert decisions["109"]["reason"] == "outside_scope"
        for c in cases:
            d = decisions[c["topic_id"]]
            assert d["case_id"] == c["case_id"]
            assert d["status"] == c["status"]
            assert d["direction"] == c["direction"]
