import hashlib
import os
import sqlite3
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .backup import snapshot, timestamp
from .maps import router as maps_router
from .recommend import router as recommend_router
from .regions import SeoulDistrict

APP_DIR = Path(__file__).resolve().parent
# Position in this list + 1 is the schema version. Append only; never edit a released file.
MIGRATIONS = sorted((APP_DIR / "migrations").glob("*.sql"))
SEOUL = timezone(timedelta(hours=9))
WholeNumber = Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)]
Area = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


def local_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=SEOUL)
    return value.astimezone(SEOUL)


def check_time_order(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and end < start:
        raise ValueError("종료 일시는 시작 일시 이후여야 합니다.")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MoneyFields(Input):
    fare: WholeNumber | None = None
    app_total: WholeNumber | None = None
    tip: WholeNumber | None = None
    extra_fee: WholeNumber | None = None


class Shift(MoneyFields):
    work_date: date
    kind: Literal["shift", "daily_total"] = "shift"
    started_at: datetime | None = None
    ended_at: datetime | None = None
    app_trip_count: WholeNumber | None = None
    satisfied_count: WholeNumber | None = None
    dissatisfied_count: WholeNumber | None = None
    personal_toll: WholeNumber | None = None
    passenger_toll: WholeNumber | None = None
    notes: Annotated[str, Field(max_length=1000)] = ""

    @model_validator(mode="after")
    def check_shift(self):
        self.started_at = local_datetime(self.started_at)
        self.ended_at = local_datetime(self.ended_at)
        check_time_order(self.started_at, self.ended_at)
        if self.started_at and self.started_at.date() != self.work_date:
            raise ValueError("근무일은 한국시간 기준 근무 시작일과 같아야 합니다.")
        if self.ended_at and self.ended_at.date() < self.work_date:
            raise ValueError("근무 종료일은 근무일 이전일 수 없습니다.")
        daily_amounts = (self.fare, self.app_total, self.tip, self.extra_fee, self.passenger_toll)
        if self.kind == "shift" and any(value is not None for value in daily_amounts):
            raise ValueError("일별 합산 금액은 과거 일별 합산 기록에 입력하세요.")
        return self


class Toll(Input):
    road: Area | None = None
    amount: WholeNumber | None = None

    @model_validator(mode="after")
    def check_entry(self):
        if self.road is None and self.amount is None:
            raise ValueError("도로 또는 통행료 금액을 입력하세요.")
        return self


class Trip(MoneyFields):
    pickup_district: SeoulDistrict
    pickup_area: Area
    dropoff_area: Area
    pickup_at: datetime | None = None
    dropoff_at: datetime | None = None
    tolls: Annotated[list[Toll], Field(max_length=30)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_trip(self):
        self.pickup_at = local_datetime(self.pickup_at)
        self.dropoff_at = local_datetime(self.dropoff_at)
        check_time_order(self.pickup_at, self.dropoff_at)
        if len(self.tolls) > 1 and any(toll.road is None for toll in self.tolls):
            raise ValueError("통행료 전체 합계와 도로별 금액은 한 운행에서 함께 입력할 수 없습니다.")
        return self


@contextmanager
def database(path: Path):
    with closing(sqlite3.connect(path, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection


def migrate(connection: sqlite3.Connection, path: Path, migrations: list[Path] | None = None) -> None:
    migrations = MIGRATIONS if migrations is None else migrations
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise RuntimeError(f"Database schema version {version} is newer than this app supports")
    if 0 < version < len(migrations):
        snapshot(path, path.with_name(f"{path.stem}.v{version}-{timestamp()}{path.suffix}"))
    for number, script in enumerate(migrations[version:], start=version + 1):
        try:
            connection.executescript(
                f"BEGIN IMMEDIATE;\n{script.read_text(encoding='utf-8')}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
        except sqlite3.Error:
            connection.rollback()
            raise


def create_app(db_path: Path | None = None) -> FastAPI:
    path = db_path if db_path is not None else Path(os.getenv("TADA_DB_PATH", "data/tada.sqlite3"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        path.parent.mkdir(parents=True, exist_ok=True)
        with database(path) as connection:
            migrate(connection, path)
        app.state.db_path = path
        yield

    app = FastAPI(title="타다 운행 기록", lifespan=lifespan)
    app.include_router(maps_router)
    app.include_router(recommend_router)
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

    @app.middleware("http")
    async def private_api_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(APP_DIR / "static" / "index.html")

    @app.get("/demo", include_in_schema=False)
    def demo():
        return FileResponse(APP_DIR / "static" / "demo.html")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        try:
            with database(app.state.db_path) as connection:
                connection.execute("SELECT 1 FROM shifts LIMIT 1").fetchone()
        except sqlite3.Error as error:
            raise HTTPException(503, "기록 데이터베이스에 연결할 수 없습니다.") from error
        return {"status": "ready"}

    @app.get("/api/shifts")
    def list_shifts(work_date: date | None = None, limit: int = Query(60, ge=1, le=200)):
        sql = """
            SELECT shifts.*, (SELECT COUNT(*) FROM trips WHERE shift_id = shifts.id)
                AS recorded_trip_count
            FROM shifts
        """
        params = []
        if work_date:
            sql += " WHERE work_date = ?"
            params.append(work_date.isoformat())
        sql += " ORDER BY work_date DESC, id DESC LIMIT ?"
        with database(app.state.db_path) as connection:
            return [dict(row) for row in connection.execute(sql, [*params, limit])]

    @app.post("/api/shifts", status_code=201)
    def create_shift(payload: Shift, request_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            route = "shifts"
            fingerprint = payload_hash(payload)
            prior_id = existing_create(connection, route, request_key, fingerprint)
            if prior_id is not None:
                return {"id": prior_id}
            shift_id = insert(connection, "shifts", payload.model_dump(mode="json"))
            record_create(connection, route, request_key, fingerprint, shift_id)
        return {"id": shift_id}

    @app.get("/api/shifts/{shift_id}")
    def get_shift(shift_id: int):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN")
            shift = dict(require_shift(connection, shift_id))
            rows = connection.execute("SELECT * FROM trips WHERE shift_id = ? ORDER BY id", (shift_id,))
            shift["trips"] = [read_trip(connection, row) for row in rows]
        return shift

    @app.put("/api/shifts/{shift_id}")
    def update_shift(shift_id: int, payload: Shift):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = require_shift(connection, shift_id)
            if current["kind"] != payload.kind:
                raise HTTPException(409, "저장한 기록의 종류는 변경할 수 없습니다.")
            values = payload.model_dump(mode="json")
            trips = connection.execute("SELECT * FROM trips WHERE shift_id = ?", (shift_id,)).fetchall()
            if any(not in_shift(values, trip) for trip in trips):
                raise HTTPException(422, "등록한 운행이 근무 시간 밖에 놓입니다. 근무 시각이나 운행 시각을 확인하세요.")
            update(connection, "shifts", shift_id, values)
        return {"id": shift_id}

    @app.delete("/api/shifts/{shift_id}")
    def delete_shift(shift_id: int):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_shift(connection, shift_id)
            connection.execute("DELETE FROM shifts WHERE id = ?", (shift_id,))
            forget_create(connection, "shifts", shift_id)
            connection.execute("DELETE FROM create_requests WHERE route = ?", (f"shifts/{shift_id}/trips",))
        return {"id": shift_id}

    @app.post("/api/shifts/{shift_id}/trips", status_code=201)
    def create_trip(
        shift_id: int,
        payload: Trip,
        request_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
    ):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            shift = require_shift(connection, shift_id)
            if shift["kind"] != "shift":
                raise HTTPException(409, "과거 일별 합산에는 상세 운행을 추가할 수 없습니다.")
            route = f"shifts/{shift_id}/trips"
            fingerprint = payload_hash(payload)
            prior_id = existing_create(connection, route, request_key, fingerprint)
            if prior_id is not None:
                return {"id": prior_id}
            trip_values = payload.model_dump(mode="json", exclude={"tolls"})
            check_trip_times(connection, shift, trip_values)
            trip_id = insert(connection, "trips", {"shift_id": shift_id, **trip_values})
            save_tolls(connection, trip_id, payload.tolls)
            record_create(connection, route, request_key, fingerprint, trip_id)
        return {"id": trip_id}

    @app.put("/api/shifts/{shift_id}/trips/{trip_id}")
    def update_trip(shift_id: int, trip_id: int, payload: Trip):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_trip(connection, shift_id, trip_id)
            trip_values = payload.model_dump(mode="json", exclude={"tolls"})
            check_trip_times(connection, require_shift(connection, shift_id), trip_values, trip_id)
            update(connection, "trips", trip_id, trip_values)
            connection.execute("DELETE FROM passenger_tolls WHERE trip_id = ?", (trip_id,))
            save_tolls(connection, trip_id, payload.tolls)
        return {"id": trip_id}

    @app.delete("/api/shifts/{shift_id}/trips/{trip_id}")
    def delete_trip(shift_id: int, trip_id: int):
        with database(app.state.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_trip(connection, shift_id, trip_id)
            connection.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
            forget_create(connection, f"shifts/{shift_id}/trips", trip_id)
        return {"id": trip_id}

    return app


def payload_hash(payload: Input) -> str:
    return hashlib.sha256(payload.model_dump_json().encode("utf-8")).hexdigest()


def existing_create(connection, route, request_key, fingerprint):
    if request_key is None:
        return None
    row = connection.execute(
        "SELECT payload_hash, record_id FROM create_requests WHERE route = ? AND request_key = ?",
        (route, str(request_key)),
    ).fetchone()
    if row is None:
        return None
    if row["payload_hash"] != fingerprint:
        raise HTTPException(409, "입력값이 달라진 재시도입니다. 이전 저장 요청을 확인하세요.")
    return row["record_id"]


def record_create(connection, route, request_key, fingerprint, record_id):
    if request_key is not None:
        connection.execute(
            "INSERT INTO create_requests VALUES (?, ?, ?, ?)",
            (route, str(request_key), fingerprint, record_id),
        )


def forget_create(connection, route, record_id):
    # SQLite can reuse a deleted id, so an old retry key must not point at a new record.
    connection.execute("DELETE FROM create_requests WHERE route = ? AND record_id = ?", (route, record_id))


def trip_span(trip) -> tuple[datetime, datetime] | None:
    times = [datetime.fromisoformat(trip[key]) for key in ("pickup_at", "dropoff_at") if trip[key]]
    return (times[0], times[-1]) if times else None


def in_shift(shift, trip) -> bool:
    span = trip_span(trip)
    if span is None:
        return True
    midnight = datetime.combine(date.fromisoformat(shift["work_date"]), time.min, SEOUL)
    # Trip times are entered in minutes, so ignore the seconds of the shift start.
    start = datetime.fromisoformat(shift["started_at"]).replace(second=0, microsecond=0) \
        if shift["started_at"] else midnight
    end = datetime.fromisoformat(shift["ended_at"]) if shift["ended_at"] else midnight + timedelta(days=2)
    return start <= span[0] and span[1] <= end


def check_trip_times(connection, shift, trip, trip_id=None) -> None:
    if not in_shift(shift, trip):
        raise HTTPException(422, "운행 시각이 근무 시간을 벗어났습니다. 날짜와 근무 시작·종료 시각을 확인하세요.")
    span = trip_span(trip)
    if span is None:
        return
    others = connection.execute(
        "SELECT * FROM trips WHERE shift_id = ? AND id IS NOT ?", (shift["id"], trip_id)
    )
    for other in others:
        taken = trip_span(other)
        if taken and span[0] < taken[1] and taken[0] < span[1]:
            raise HTTPException(
                422,
                f"다른 운행({other['pickup_area']} → {other['dropoff_area']}, "
                f"{taken[0]:%H:%M}~{taken[1]:%H:%M})과 시간이 겹칩니다.",
            )


def require_shift(connection, shift_id):
    row = connection.execute("SELECT * FROM shifts WHERE id = ?", (shift_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "근무 기록을 찾을 수 없습니다.")
    return row


def require_trip(connection, shift_id, trip_id):
    row = connection.execute(
        "SELECT * FROM trips WHERE shift_id = ? AND id = ?", (shift_id, trip_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "해당 근무에서 운행을 찾을 수 없습니다.")
    return row


def read_trip(connection, row):
    trip = dict(row)
    tolls = connection.execute(
        "SELECT road, amount FROM passenger_tolls WHERE trip_id = ? ORDER BY id",
        (trip["id"],),
    )
    trip["tolls"] = [dict(toll) for toll in tolls]
    return trip


# Table names and column keys come from internal constants and validated model fields.
def insert(connection, table, values):
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    cursor = connection.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values())
    )
    return cursor.lastrowid


def update(connection, table, record_id, values):
    assignments = ", ".join(f"{column} = ?" for column in values)
    connection.execute(
        f"UPDATE {table} SET {assignments} WHERE id = ?", (*values.values(), record_id)
    )


def save_tolls(connection, trip_id, tolls):
    connection.executemany(
        "INSERT INTO passenger_tolls (trip_id, road, amount) VALUES (?, ?, ?)",
        [(trip_id, toll.road, toll.amount) for toll in tolls],
    )


app = create_app()
