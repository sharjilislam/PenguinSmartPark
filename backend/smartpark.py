"""Persistent campus parking demo. Existing course API remains available."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import random
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.availability import AvailabilityService
from backend.models import ParkingLot
from backend.walking import CAMPUS, walking_times

ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger(__name__)
ROLES = Literal["STUDENT", "FACULTY_STAFF", "VISITOR", "FACULTY", "STAFF"]
LOW_PERCENT = 5


def permit_role(role):
    return "FACULTY_STAFF" if role in ("FACULTY", "STAFF") else role


def low_limit(capacity):
    return capacity * LOW_PERCENT // 100
LOTS = {lot["id"]: lot for lot in CAMPUS["lots"]}
BUILDINGS = {building["id"]: building for building in CAMPUS["buildings"]}


@contextmanager
def database(write=False):
    url = os.getenv("DATABASE_URL")
    if url:
        from psycopg import connect
        from psycopg.rows import dict_row
        db = connect(url, row_factory=dict_row)
    else:
        db = sqlite3.connect(os.getenv("SMARTPARK_DB", str(ROOT / "data" / "smartpark.sqlite3")), timeout=15)
        db.row_factory = sqlite3.Row
    try:
        if write and not url:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def query(db, sql, *params):
    return db.execute(sql.replace("?", "%s") if os.getenv("DATABASE_URL") else sql, params)


def initialize():
    with database(write=True) as db:
        query(db, """CREATE TABLE IF NOT EXISTS lots (
            id INTEGER PRIMARY KEY, capacity INTEGER NOT NULL, ada INTEGER NOT NULL,
            occupied INTEGER NOT NULL, ada_occupied INTEGER NOT NULL,
            closed INTEGER NOT NULL DEFAULT 0, reopen_at BIGINT, reason TEXT NOT NULL DEFAULT ''
        )""")
        query(db, """CREATE TABLE IF NOT EXISTS watches (
            id TEXT PRIMARY KEY, payload TEXT NOT NULL, severity INTEGER NOT NULL,
            expires BIGINT NOT NULL
        )""")
        query(db, """CREATE TABLE IF NOT EXISTS admin_sessions (
            id TEXT PRIMARY KEY, expires BIGINT NOT NULL
        )""")
        query(db, """CREATE TABLE IF NOT EXISTS login_attempts (
            id TEXT PRIMARY KEY, count INTEGER NOT NULL, expires BIGINT NOT NULL
        )""")
        query(db, """CREATE TABLE IF NOT EXISTS campus_records (
            kind TEXT NOT NULL, id TEXT NOT NULL, metadata TEXT NOT NULL,
            PRIMARY KEY (kind, id)
        )""")
        for kind, records in (("lot", LOTS.values()), ("building", BUILDINGS.values())):
            for record in records:
                query(db, """INSERT INTO campus_records VALUES (?, ?, ?)
                    ON CONFLICT (kind, id) DO NOTHING""",
                      kind, str(record["id"]), json.dumps(record))
        for lot in LOTS.values():
            query(db, """INSERT INTO lots (id, capacity, ada, occupied, ada_occupied)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING""",
                lot["id"], lot["capacity"], lot["ada"], lot["capacity"] - lot["ada"] - 8,
                max(0, lot["ada"] - 3))


def domain(row, now):
    info = LOTS[row["id"]]
    closed = row["closed"] and (row["reopen_at"] is None or row["reopen_at"] > now)
    return ParkingLot(row["id"], info["name"], row["capacity"], row["occupied"],
                      row["ada"], row["ada_occupied"], "CLOSED" if closed else "OPEN",
                      info["roles"])


def snapshot(db):
    now = time.time()
    result = []
    for row in query(db, """SELECT lots.*, campus_records.metadata FROM lots
        JOIN campus_records ON campus_records.kind='lot' AND campus_records.id=CAST(lots.id AS TEXT)
        ORDER BY lots.id"""):
        lot = domain(row, now)
        metadata = json.loads(row["metadata"])
        metadata["roles"] = list(dict.fromkeys(map(permit_role, metadata["roles"])))
        result.append({
            **metadata, "status": lot.status, "capacity": lot.capacity,
            "ada": lot.ada_capacity, "occupied": lot.occupied, "ada_occupied": lot.ada_occupied,
            "regular_available": lot.get_open_spots(), "ada_available": lot.get_open_ada_spots(),
            "regular_alert": severity(lot.get_open_spots(), lot.capacity - lot.ada_capacity, lot.status),
            "ada_alert": severity(lot.get_open_ada_spots(), lot.ada_capacity, lot.status),
            "reopen_at": row["reopen_at"] if lot.status == "CLOSED" else None,
            "reason": row["reason"] if lot.status == "CLOSED" else "",
        })
    return result


def recommend(lots, role, building, ada):
    estimates = walking_times(building)
    available = "ada_available" if ada else "regular_available"
    eligible = [
        {**lot, "walk_minutes": estimates.get(lot["id"])}
        for lot in lots
        if lot["status"] == "OPEN" and role in lot["roles"] and lot[available] > 0
    ]
    eligible.sort(key=lambda lot: (
        lot["walk_minutes"] is None, lot["walk_minutes"] or 0, lot["id"]
    ))
    return eligible[:3]


def simulate():
    with database(write=True) as db:
        suffix = " FOR UPDATE" if os.getenv("DATABASE_URL") else ""
        rows = list(query(db, "SELECT * FROM lots ORDER BY id" + suffix))
        for row in random.sample(rows, min(len(rows), 3)):
            lot = domain(row, time.time())
            ada = lot.ada_capacity > 0 and random.random() < 0.25
            count = lot.ada_occupied if ada else lot.occupied
            open_spaces = lot.get_open_ada_spots() if ada else lot.get_open_spots()
            kind = "ENTER" if lot.status == "OPEN" and open_spaces and (
                count == 0 or random.random() < .58
            ) else "EXIT"
            if kind == "EXIT" and count == 0:
                continue
            AvailabilityService().process_event(lot, kind, ada)
            query(db, "UPDATE lots SET occupied=?, ada_occupied=? WHERE id=?",
                  lot.occupied, lot.ada_occupied, lot.lot_id)


def severity(count, capacity, status):
    if status != "OPEN" or capacity == 0:
        return 0
    return 2 if count == 0 else 1 if count <= low_limit(capacity) else 0


def deliver_alerts():
    if not os.getenv("VAPID_PRIVATE_KEY"):
        return
    from pywebpush import WebPushException, webpush

    with database(write=True) as db:
        query(db, "DELETE FROM watches WHERE expires <= ?", int(time.time()))
        watches = list(query(db, "SELECT * FROM watches"))
        lots = snapshot(db)
    indexed = {lot["id"]: lot for lot in lots}
    for watch in watches:
        data = json.loads(watch["payload"])
        data["role"] = permit_role(data["role"])
        lot = indexed[data["lot_id"]]
        if data["role"] not in lot["roles"]:
            continue
        current = lot["ada_alert" if data["ada"] else "regular_alert"]
        previous = watch["severity"]
        if current > previous:
            options = recommend([item for item in lots if item["id"] != lot["id"]],
                                data["role"], data["building"], data["ada"])
            alternative = options[0]["name"] if options else None
            message = {
                "title": lot["name"] + (" is full" if current == 2 else " is filling up"),
                "body": f"Next option: {alternative}. Open SmartPark to choose."
                        if alternative else "Open SmartPark to check availability.",
                "url": "/?" + urlencode({
                    "role": data["role"], "building": data["building"],
                    "ada": int(data["ada"]),
                }),
            }
            try:
                webpush(subscription_info=data["subscription"], data=json.dumps(message),
                        vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
                        vapid_claims={"sub": os.environ["VAPID_SUBJECT"]}, timeout=5, ttl=120)
            except WebPushException as error:
                if error.response is not None and error.response.status_code in (404, 410):
                    with database(write=True) as db:
                        query(db, "DELETE FROM watches WHERE id=? AND payload=?",
                              watch["id"], watch["payload"])
                continue
        # Keep a full warning latched until the lot recovers above the threshold.
        if current == 0 or current > previous:
            with database(write=True) as db:
                query(db, "UPDATE watches SET severity=? WHERE id=? AND payload=?",
                      current, watch["id"], watch["payload"])


async def worker():
    while True:
        await asyncio.sleep(5)
        try:
            if os.getenv("SMARTPARK_SIMULATION", "1") == "1":
                await asyncio.to_thread(simulate)
            await asyncio.to_thread(deliver_alerts)
        except Exception:
            LOG.exception("Parking worker tick failed")


@asynccontextmanager
async def lifespan(_app):
    initialize()
    task = asyncio.create_task(worker()) if os.getenv("SMARTPARK_WORKER", "1") == "1" else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="Penguin SmartPark", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=ROOT / "frontend"), name="assets")


@app.get("/", include_in_schema=False)
@app.get("/admin", include_in_schema=False)
def page():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(ROOT / "frontend" / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    with database() as db:
        query(db, "SELECT 1")
    return {"status": "healthy"}


@app.get("/api/campus")
def campus():
    with database() as db:
        buildings = [json.loads(row["metadata"]) for row in query(
            db, "SELECT metadata FROM campus_records WHERE kind='building'"
        )]
    return {"buildings": sorted(buildings, key=lambda building: building["name"]),
            "push_key": push_key()}


def push_key():
    if os.getenv("VAPID_PRIVATE_KEY") and os.getenv("VAPID_SUBJECT"):
        return os.getenv("VAPID_PUBLIC_KEY")
    return None


@app.get("/api/parking")
def parking(role: ROLES, building: str, ada: bool = False):
    role = permit_role(role)
    if building not in BUILDINGS:
        raise HTTPException(404, "Unknown building")
    with database() as db:
        lots = snapshot(db)
    return {"lots": [lot for lot in lots if role in lot["roles"]],
            "recommendations": recommend(lots, role, building, ada)}


class Login(BaseModel):
    password: str = Field(max_length=256)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def same_origin(request):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Cross-origin request refused")


def admin(request):
    token = request.cookies.get("smartpark_admin")
    if token:
        with database() as db:
            row = query(db, "SELECT expires FROM admin_sessions WHERE id=?", digest(token)).fetchone()
        if row and row["expires"] > time.time():
            return
    raise HTTPException(401, "Parking Services login required")


@app.post("/api/admin/login")
def login(data: Login, request: Request, response: Response):
    same_origin(request)
    expected = os.getenv("SMARTPARK_ADMIN_PASSWORD")
    if not expected or len(expected) < 12:
        raise HTTPException(503, "Configure the Parking Services password")
    now = int(time.time())
    with database(write=True) as db:
        query(db, "DELETE FROM login_attempts WHERE expires <= ?", now)
        bucket = digest(request.client.host)
        query(db, """INSERT INTO login_attempts VALUES (?, 1, ?)
            ON CONFLICT (id) DO UPDATE SET count=login_attempts.count+1""", bucket, now + 60)
        attempts = query(db, "SELECT count FROM login_attempts WHERE id=?", bucket).fetchone()
        if attempts["count"] <= 10 and hmac.compare_digest(data.password.encode(), expected.encode()):
            token = secrets.token_urlsafe(32)
            query(db, "DELETE FROM admin_sessions WHERE expires <= ?", now)
            query(db, "INSERT INTO admin_sessions VALUES (?, ?)", digest(token), now + 8*3600)
        else:
            token = None
    if token is None:
        raise HTTPException(429 if attempts["count"] > 10 else 401, "Login failed")
    local = request.url.hostname in ("127.0.0.1", "localhost", "testserver")
    response.set_cookie("smartpark_admin", token, max_age=8*3600, httponly=True,
                        secure=not local or request.url.scheme == "https", samesite="strict")
    return {"ok": True}


@app.post("/api/admin/logout")
def logout(request: Request, response: Response):
    same_origin(request)
    token = request.cookies.get("smartpark_admin")
    if token:
        with database(write=True) as db:
            query(db, "DELETE FROM admin_sessions WHERE id=?", digest(token))
    response.delete_cookie("smartpark_admin")
    return {"ok": True}


@app.get("/api/admin/lots")
def admin_lots(request: Request):
    admin(request)
    with database() as db:
        return snapshot(db)


class LotUpdate(BaseModel):
    capacity: int = Field(ge=0, le=50000)
    ada: int = Field(ge=0, le=50000)
    closed: bool
    reopen_at: int | None = Field(default=None, ge=0, le=4102444800)
    reason: str = Field(default="", max_length=250)
    roles: list[ROLES] | None = Field(default=None, min_length=1, max_length=5)
    directions: str | None = Field(default=None, min_length=1, max_length=200)
    entrance_verified: bool | None = None


@app.put("/api/admin/lots/{lot_id}")
def update_lot(lot_id: int, data: LotUpdate, request: Request):
    same_origin(request)
    admin(request)
    with database(write=True) as db:
        suffix = " FOR UPDATE" if os.getenv("DATABASE_URL") else ""
        row = query(db, "SELECT * FROM lots WHERE id=?" + suffix, lot_id).fetchone()
        if not row:
            raise HTTPException(404, "Unknown lot")
        if data.ada < row["ada_occupied"] or data.capacity - data.ada < row["occupied"]:
            raise HTTPException(409, "Capacity cannot be lower than the current occupancy")
        if data.closed and data.reopen_at is not None and data.reopen_at <= time.time():
            raise HTTPException(422, "Reopening time must be in the future")
        query(db, """UPDATE lots SET capacity=?, ada=?, closed=?, reopen_at=?, reason=? WHERE id=?""",
              data.capacity, data.ada, int(data.closed), data.reopen_at if data.closed else None,
              data.reason if data.closed else "", lot_id)
        record = query(db, "SELECT metadata FROM campus_records WHERE kind='lot' AND id=?", str(lot_id)).fetchone()
        metadata = json.loads(record["metadata"])
        if data.roles is not None:
            metadata["roles"] = list(dict.fromkeys(map(permit_role, data.roles)))
        if data.directions is not None:
            if not data.directions.strip():
                raise HTTPException(422, "Enter an address or coordinates for directions")
            if metadata["directions"] != data.directions.strip():
                metadata["entrance_verified"] = False
            metadata["directions"] = data.directions.strip()
        if data.entrance_verified is not None:
            metadata["entrance_verified"] = data.entrance_verified
        query(db, "UPDATE campus_records SET metadata=? WHERE kind='lot' AND id=?",
              json.dumps(metadata), str(lot_id))
    return {"ok": True}


class PushKeys(BaseModel):
    auth: str = Field(pattern=r"^[A-Za-z0-9_-]{22,24}$")
    p256dh: str = Field(pattern=r"^[A-Za-z0-9_-]{87,90}$")


class Subscription(BaseModel):
    endpoint: str = Field(max_length=1800)
    keys: PushKeys


class Watch(BaseModel):
    role: ROLES
    building: str
    lot_id: int
    ada: bool = False
    subscription: Subscription


PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com",
              "web.push.apple.com", "wns2-par02p.notify.windows.com"}


@app.post("/api/watch")
def watch(data: Watch, request: Request):
    same_origin(request)
    if not push_key():
        raise HTTPException(503, "Push notifications are not configured")
    try:
        url = urlsplit(data.subscription.endpoint)
        host = url.hostname or ""
    except ValueError as error:
        raise HTTPException(422, "Invalid push endpoint") from error
    if url.scheme != "https" or url.netloc != host or not (
        host in PUSH_HOSTS or host.endswith(".push.apple.com") or
        host.endswith(".notify.windows.com")
    ):
        raise HTTPException(422, "Unsupported push service")
    if data.building not in BUILDINGS or data.lot_id not in LOTS:
        raise HTTPException(422, "Invalid parking selection")
    watch_id = digest(data.subscription.endpoint)
    data.role = permit_role(data.role)
    payload = data.model_dump_json()
    with database(write=True) as db:
        lot = query(db, "SELECT metadata FROM campus_records WHERE kind='lot' AND id=?", str(data.lot_id)).fetchone()
        if not lot or permit_role(data.role) not in map(permit_role, json.loads(lot["metadata"])["roles"]):
            raise HTTPException(422, "This parking role cannot use the selected lot")
        existing = query(db, "SELECT payload FROM watches WHERE id=?", watch_id).fetchone()
        if existing:
            auth = json.loads(existing["payload"])["subscription"]["keys"]["auth"]
            if not hmac.compare_digest(auth, data.subscription.keys.auth):
                raise HTTPException(403, "Subscription verification failed")
        query(db, """INSERT INTO watches VALUES (?, ?, 0, ?) ON CONFLICT (id) DO UPDATE SET
            severity=CASE WHEN watches.payload=excluded.payload THEN watches.severity ELSE 0 END,
            payload=excluded.payload, expires=excluded.expires""",
              watch_id, payload, int(time.time()) + 3600)
    return {"ok": True}


@app.delete("/api/watch")
def stop_watch(data: Subscription, request: Request):
    same_origin(request)
    with database(write=True) as db:
        row = query(db, "SELECT payload FROM watches WHERE id=?", digest(data.endpoint)).fetchone()
        if row:
            stored = json.loads(row["payload"])["subscription"]["keys"]["auth"]
            if hmac.compare_digest(stored, data.keys.auth):
                query(db, "DELETE FROM watches WHERE id=? AND payload=?", digest(data.endpoint), row["payload"])
    return {"ok": True}
