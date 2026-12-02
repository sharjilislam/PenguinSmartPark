import json
import time

import pytest
from fastapi.testclient import TestClient

from backend import smartpark


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SMARTPARK_DB", str(tmp_path / "parking.sqlite3"))
    monkeypatch.setenv("SMARTPARK_WORKER", "0")
    monkeypatch.setenv("SMARTPARK_ADMIN_PASSWORD", "test-admin-password")
    with TestClient(smartpark.app) as client:
        yield client


def test_driver_uses_mapped_walking_routes_and_can_filter_ada(client):
    assert client.get("/").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/health").json() == {"status": "healthy"}
    campus = client.get("/api/campus").json()
    meshel = next(building for building in campus["buildings"] if building["name"] == "Meshel Hall")
    params = {"role": "STUDENT", "building": meshel["id"]}
    regular = client.get("/api/parking", params=params).json()["recommendations"]
    assert len(regular) == 3
    assert all(lot["walk_minutes"] is not None for lot in regular)
    assert [lot["walk_minutes"] for lot in regular] == sorted(lot["walk_minutes"] for lot in regular)
    selected = regular[0]
    with smartpark.database(write=True) as db:
        smartpark.query(db, "UPDATE lots SET occupied=capacity-ada WHERE id=?", selected["id"])
    results = client.get("/api/parking", params=params).json()["recommendations"]
    assert selected["id"] not in {lot["id"] for lot in results}
    ada = client.get("/api/parking", params={**params, "ada": True}).json()["recommendations"]
    assert selected["id"] in {lot["id"] for lot in ada}
    visitors = client.get("/api/parking", params={**params, "role": "VISITOR"}).json()["lots"]
    assert visitors and all("VISITOR" in lot["roles"] for lot in visitors)


def test_admin_timed_closure_and_capacity_persist(client, monkeypatch):
    assert client.get("/api/admin/lots").status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/admin/login", json={"password": "test-admin-password"}).status_code == 200
    assert client.put("/api/admin/lots/130", headers={"Origin": "https://elsewhere.example"},
                      json={"capacity": 250, "ada": 8, "closed": True}).status_code == 403
    close_until = int(time.time()) + 600
    update = {"capacity": 250, "ada": 8, "closed": True, "reopen_at": close_until, "reason": "Maintenance",
              "roles": ["FACULTY"], "directions": "453 Wick Avenue", "entrance_verified": True}
    assert client.put("/api/admin/lots/130", json=update).status_code == 200
    assert client.put("/api/admin/lots/130", json={**update, "capacity": 1}).status_code == 409

    def read():
        return next(lot for lot in client.get("/api/admin/lots").json() if lot["id"] == 130)

    assert read()["status"] == "CLOSED"
    assert read()["reason"] == "Maintenance"
    smartpark.initialize()
    assert read()["capacity"] == 250
    assert read()["roles"] == ["FACULTY_STAFF"]
    assert read()["directions"] == "453 Wick Avenue"
    monkeypatch.setattr(smartpark.time, "time", lambda: close_until)
    assert read()["status"] == "OPEN"
    assert read()["reopen_at"] is None
    assert client.post("/api/admin/logout").status_code == 200
    assert client.get("/api/admin/lots").status_code == 401


def test_simulation_updates_valid_occupancy(client):
    with smartpark.database() as db:
        initial = smartpark.snapshot(db)
    for _ in range(20):
        smartpark.simulate()
    with smartpark.database() as db:
        updated = smartpark.snapshot(db)
    assert initial != updated
    assert all(0 <= lot["ada_available"] <= lot["ada"] for lot in updated)
    assert all(0 <= lot["regular_available"] <= lot["capacity"] - lot["ada"] for lot in updated)


def test_background_push_sends_low_and_full_once(client, monkeypatch):
    webpush = pytest.importorskip("pywebpush")
    for name in ("VAPID_PRIVATE_KEY", "VAPID_PUBLIC_KEY", "VAPID_SUBJECT"):
        monkeypatch.setenv(name, "test")
    sent = []
    monkeypatch.setattr(webpush, "webpush", lambda **args: sent.append(json.loads(args["data"])))
    building = next(iter(smartpark.BUILDINGS))
    watch = {
        "role": "STUDENT", "building": building, "lot_id": 130, "ada": False,
        "subscription": {
            "endpoint": "https://fcm.googleapis.com/fcm/send/demo",
            "keys": {"auth": "a" * 22, "p256dh": "b" * 87}
        },
    }
    with smartpark.database(write=True) as db:
        smartpark.query(db, "UPDATE lots SET occupied=capacity-ada-12 WHERE id=130")
    assert client.post("/api/watch", json=watch).status_code == 200
    smartpark.deliver_alerts()
    assert not sent
    for count in (12, 11, 10, 0, 0):
        with smartpark.database(write=True) as db:
            smartpark.query(db, "UPDATE lots SET occupied=capacity-ada-? WHERE id=130", count)
        smartpark.deliver_alerts()
    assert [alert["title"].split(" is ")[-1] for alert in sent] == ["filling up", "full"]
    assert all("Next option:" in alert["body"] and alert["url"].startswith("/?") for alert in sent)
    assert client.request("DELETE", "/api/watch", json=watch["subscription"]).status_code == 200
    with smartpark.database() as db:
        assert smartpark.query(db, "SELECT * FROM watches").fetchone() is None


def test_percentage_calculated_for_each_space_type():
    assert smartpark.severity(5, 100, "OPEN") == 1
    assert smartpark.severity(6, 100, "OPEN") == 0
    assert smartpark.severity(2, 40, "OPEN") == 1
    assert smartpark.severity(3, 40, "OPEN") == 0
    assert smartpark.severity(1, 8, "OPEN") == 0
    assert smartpark.severity(0, 8, "OPEN") == 2
    assert smartpark.severity(0, 0, "OPEN") == 0
