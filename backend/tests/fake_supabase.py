"""In-memory stand-in for the Supabase client, covering the calls the service layer makes.

Rows live in ``tables``; stored files live in ``storage_objects``. The brands table
enforces the case-insensitive unique name per owner the way the real
``uq_brands_owner_name_ci`` index does, and rows get ids and timestamps on insert.
"""

from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from postgrest.exceptions import APIError


def _now() -> str:
    return datetime.now(UTC).isoformat()


class _Query:
    def __init__(self, client: "FakeSupabaseClient", table: str):
        self._client = client
        self._table = table
        self._filters: list = []
        self._action = "select"
        self._payload = None
        self._single = False
        self._order: tuple[str, bool] | None = None
        self._on_conflict: str | None = None
        self._negate_next = False

    # -- actions -----------------------------------------------------------
    def select(self, _columns="*"):
        self._action = "select"
        return self

    def insert(self, payload):
        self._action, self._payload = "insert", payload
        return self

    def update(self, payload):
        self._action, self._payload = "update", payload
        return self

    def upsert(self, payload, on_conflict=None):
        self._action, self._payload, self._on_conflict = "upsert", payload, on_conflict
        return self

    def delete(self):
        self._action = "delete"
        return self

    # -- filters -----------------------------------------------------------
    def _add(self, predicate):
        if self._negate_next:
            self._negate_next = False
            self._filters.append(lambda row: not predicate(row))
        else:
            self._filters.append(predicate)
        return self

    def eq(self, key, value):
        return self._add(lambda row: row.get(key) == value)

    def in_(self, key, values):
        values = list(values)
        return self._add(lambda row: row.get(key) in values)

    def is_(self, key, value):
        expected = None if value == "null" else value
        return self._add(lambda row: row.get(key) is expected)

    @property
    def not_(self):
        self._negate_next = True
        return self

    def order(self, key, desc=False):
        self._order = (key, desc)
        return self

    def maybe_single(self):
        self._single = True
        return self

    # -- execution ---------------------------------------------------------
    def _matching(self) -> list[dict]:
        rows = self._client.tables.setdefault(self._table, [])
        return [row for row in rows if all(f(row) for f in self._filters)]

    def execute(self):
        rows = self._client.tables.setdefault(self._table, [])
        if self._action == "select":
            data = [deepcopy(row) for row in self._matching()]
            if self._order:
                key, desc = self._order
                data.sort(key=lambda row: row.get(key) or "", reverse=desc)
            if self._single:
                if not data:
                    return None
                return SimpleNamespace(data=data[0])
            return SimpleNamespace(data=data)
        if self._action == "insert":
            payloads = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = [self._client._insert(self._table, p) for p in payloads]
            return SimpleNamespace(data=[deepcopy(r) for r in inserted])
        if self._action == "update":
            updated = []
            for row in self._matching():
                candidate = {**row, **self._payload}
                self._client._check_constraints(self._table, candidate, exclude=row)
                row.update(self._payload)
                row["updated_at"] = _now()
                updated.append(deepcopy(row))
            return SimpleNamespace(data=updated)
        if self._action == "upsert":
            key = self._on_conflict
            existing = next((r for r in rows if r.get(key) == self._payload.get(key)), None)
            if existing is None:
                return SimpleNamespace(data=[deepcopy(self._client._insert(self._table, self._payload))])
            existing.update(self._payload)
            existing["updated_at"] = _now()
            return SimpleNamespace(data=[deepcopy(existing)])
        if self._action == "delete":
            doomed = self._matching()
            self._client.tables[self._table] = [r for r in rows if r not in doomed]
            return SimpleNamespace(data=[deepcopy(r) for r in doomed])
        raise AssertionError(f"unsupported action {self._action}")


class _Bucket:
    def __init__(self, client: "FakeSupabaseClient", bucket: str):
        self._client = client
        self._bucket = bucket

    def upload(self, path, data, _options=None):
        self._client.storage_objects[(self._bucket, path)] = data
        return SimpleNamespace(path=path)

    def remove(self, paths):
        for path in paths:
            self._client.storage_objects.pop((self._bucket, path), None)
        return []


class _Storage:
    def __init__(self, client: "FakeSupabaseClient"):
        self._client = client

    def from_(self, bucket):
        return _Bucket(self._client, bucket)


class _Rpc:
    def __init__(self, client: "FakeSupabaseClient", name: str, params: dict):
        self._client = client
        self._name = name
        self._params = params

    def execute(self):
        self._client.rpc_calls.append((self._name, self._params))
        return SimpleNamespace(data=None)


class FakeSupabaseClient:
    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.storage_objects: dict[tuple[str, str], bytes] = {}
        self.rpc_calls: list[tuple[str, dict]] = []
        self.storage = _Storage(self)

    def table(self, name: str) -> _Query:
        return _Query(self, name)

    def rpc(self, name: str, params: dict) -> _Rpc:
        return _Rpc(self, name, params)

    # -- helpers for tests -------------------------------------------------
    def seed(self, table: str, **row) -> dict:
        return deepcopy(self._insert(table, row))

    def rows(self, table: str) -> list[dict]:
        return deepcopy(self.tables.get(table, []))

    # -- internals ---------------------------------------------------------
    def _insert(self, table: str, payload: dict) -> dict:
        now = _now()
        row = {"id": str(uuid4()), "created_at": now, "updated_at": now, **payload}
        self._check_constraints(table, row)
        self.tables.setdefault(table, []).append(row)
        return row

    def _check_constraints(self, table: str, candidate: dict, exclude: dict | None = None) -> None:
        if table != "brands":
            return
        for row in self.tables.get("brands", []):
            if row is exclude:
                continue
            if (
                row["owner_user_id"] == candidate["owner_user_id"]
                and row["name"].lower() == candidate["name"].lower()
            ):
                raise APIError(
                    {
                        "message": 'duplicate key value violates unique constraint "uq_brands_owner_name_ci"',
                        "code": "23505",
                        "hint": None,
                        "details": None,
                    }
                )
