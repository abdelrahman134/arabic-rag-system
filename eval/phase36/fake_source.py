"""A made-up source application: AIS data that arrives late, twice, broken or corrected.

    python -m eval.phase36.fake_source --port 9036 --ships 40 --days 30

It has the three doors that an import can use: an HTTP API, rows for a database, and files. Every
value is synthetic. ``World.truth()`` is what must be in the store at the end, computed without
any code of the import.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import random
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

Row = dict[str, Any]
START = datetime(2026, 11, 1, tzinfo=UTC)
STEP = timedelta(hours=6)
PORTS = ["PORT SAID", "SUEZ", "SAFAGA", "DAMIETTA"]
USER, PASSWORD = "reader", "not-a-real-password"


def iso(t: datetime) -> str:
    """UTC with Z."""
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


class World:
    """All rows with the time at which the source application got them (``received_at``)."""

    def __init__(self, ships: int = 12, days: int = 30, minutes: int = 60, seed: int = 36) -> None:
        """``minutes``: time between two reports of a ship."""
        self.end = START + timedelta(days=days)
        self.now = self.end  # what the API shows; tests move it
        self.rng = random.Random(seed)
        self.tables: dict[str, list[Row]] = {
            "positions": [], "events": [], "sightings": [], "tracked": [], "screening": [],
        }  # fmt: skip
        self.broken: list[Row] = []
        self.fleet = [(f"6221{i:05d}", f"FAKE STAR {i:03d}") for i in range(ships)]
        self.renamed: dict[str, str] = {}  # column -> new name: the source changed its export
        self.mode = ""  # "off", "slow", "error"
        self.requests = 0
        self.hosts: set[str] = set()
        self._fill(minutes)

    def _fill(self, minutes: int) -> None:
        r, step = self.rng, timedelta(minutes=minutes)
        seq = 0
        for i, (mmsi, name) in enumerate(self.fleet):
            lat, lon = 29.0 + r.random() * 3, 32.0 + r.random()
            t = START + timedelta(minutes=r.randrange(minutes))
            quiet = START + timedelta(days=3 + i % 20, hours=r.randrange(24))
            while t < self.end:
                if quiet <= t < quiet + timedelta(hours=9 + i % 30):  # a real gap of this ship
                    t += step
                    continue
                lat = min(33.0, max(20.0, lat + r.uniform(-0.05, 0.05)))
                lon = min(40.0, max(30.0, lon + r.uniform(-0.05, 0.05)))
                late = timedelta(minutes=2)
                if r.random() < 0.02:
                    late = timedelta(hours=r.randrange(1, 20))  # a late row
                row = {
                    "id": f"p{seq}", "mmsi": mmsi, "at": iso(t), "lat": round(lat, 5),
                    "lon": round(lon, 5), "sog": round(r.uniform(0, 18), 1),
                    "cog": r.randrange(360), "nav_status": r.choice([0, 0, 1, 5]),
                    "source": "terrestrial", "received_at": iso(t + late),
                    "updated_at": iso(t + late),
                }  # fmt: skip
                self.tables["positions"].append(row)
                seq += 1
                if r.random() < 0.01:  # corrected later, under the same ID
                    again = t + late + timedelta(hours=r.randrange(1, 40))
                    fix = row | {"sog": 1.5, "received_at": iso(again), "updated_at": iso(again)}
                    self.tables["positions"].append(fix)
                if r.random() < 0.004:  # broken in different ways
                    bad = row | {"id": f"b{seq}"} | r.choice(
                        [{"lat": 991.0}, {"at": "yesterday"}, {"sog": "fast"}, {"mmsi": "12"},
                         {"at": iso(self.end + timedelta(days=900))}, {"lon": ""}]
                    )  # fmt: skip
                    self.tables["positions"].append(bad)
                    self.broken.append(bad)
                t += step + timedelta(seconds=r.randrange(60))
            for k in range(8):
                t = START + timedelta(hours=r.randrange(1, int((self.end - START).days * 24)))
                self.tables["events"].append(
                    {"id": f"e{i}-{k}", "mmsi": mmsi, "kind": r.choice(["ais_gap", "loitering"]),
                     "severity": r.choice(["info", "warning", "critical"]), "occurred_at": iso(t),
                     "lat": 30.0, "lon": 32.5, "received_at": iso(t + timedelta(minutes=5))}
                )  # fmt: skip
            self.tables["sightings"].append(
                {"id": f"s{i}", "ship": name, "navy": "Testland", "place": "Port Test",
                 "seen_at": iso(START + timedelta(days=i % 28)),
                 "received_at": iso(START + timedelta(days=i % 28, hours=1))}
            )  # fmt: skip

    def vessels(self) -> list[Row]:
        """Present state of the tracked ships: the destination changes every ten days."""
        n = (self.now - START).days // 10
        return [
            {"mmsi": m, "name": name, "imo": f"9{int(m) % 1000000:06d}", "flag": "PA",
             "ship_type": "Cargo", "destination": PORTS[n % 4],
             "last_seen_at": iso(START + timedelta(days=10 * n)), "built": 2001 + i % 20}
            for i, (m, name) in enumerate(self.fleet)
        ]  # fmt: skip

    def rows(self, table: str, since: str = "") -> list[Row]:
        """What the application shows at ``now``, oldest first."""
        if table == "tracked":
            rows = self.vessels()
        else:
            now = iso(self.now)
            rows = [
                x
                for x in self.tables[table]
                if x["received_at"] <= now and (not since or x["received_at"] >= since)
            ]
            rows.sort(key=lambda x: (x["received_at"], str(x["id"])))
        return [{self.renamed.get(k, k): v for k, v in x.items()} for x in rows]

    def truth(self, table: str = "positions") -> dict[str, Row]:
        """ID -> the newest good version of every record up to ``now``."""
        bad = {x["id"] for x in self.broken}
        out: dict[str, Row] = {}
        for x in self.rows(table):
            if x["id"] not in bad:
                out[x["id"]] = x
        return out

    def export(self, to: Path, table: str, since: str = "", name: str = "") -> Path:
        """A CSV file as another program would write it."""
        rows = self.rows(table, since)
        path = to / (name or f"{table}-{self.now:%Y%m%d%H%M}.csv")
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, list(rows[0]) if rows else ["id"])
            w.writeheader()
            w.writerows(rows)
        return path


class _Handler(BaseHTTPRequestHandler):
    world: World

    def log_message(self, *args: Any) -> None:
        """Quiet."""

    def _send(self, status: int, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        """``/api/<table>?since=&page=&size=``."""
        w = self.world
        w.requests += 1
        w.hosts.add(self.headers.get("Host", ""))
        want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if self.headers.get("Authorization") != want:
            return self._send(401, {"error": "login"})
        if w.mode == "error" or (w.mode == "flaky" and w.requests % 3 == 1):
            return self._send(503, {"error": "busy"})
        url = urlsplit(self.path)
        table = url.path.removeprefix("/api/")
        if table not in w.tables:
            return self._send(404, {"error": "no such table"})
        p = {k: v[0] for k, v in parse_qs(url.query).items()}
        size, page = int(p.get("size", 500)), int(p.get("page", 1))
        rows = w.rows(table, p.get("since", ""))[(page - 1) * size : page * size]
        self._send(200, {"data": {"items": rows}, "page": page})

    def do_POST(self) -> None:
        """An import must never write."""
        raise AssertionError("the source was written to")


@contextmanager
def serve(world: World, port: int = 0) -> Iterator[str]:
    """The application at ``http://127.0.0.1:<port>``."""
    handler = type("Handler", (_Handler,), {"world": world})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


CONFIG: dict[str, Any] = {
    "source": {
        "type": "http",
        "retries": 2,
        "settle_s": 0,
        "http": {
            "auth": "basic",
            "rows": "data.items",
            "paging": {"kind": "page", "param": "page", "size_param": "size", "size": 2000},
        },
    },
    "time_zone": "UTC",
    "tables": {
        "positions": {
            "source": "api/positions",
            "delivery": "new",
            "cursor": {"column": "received_at", "kind": "time", "param": "since"},
            "id": "id",
            "updated": "updated_at",
            "columns": {
                "mmsi": "mmsi", "time": "at", "speed": "sog", "course": "cog", "lat": "lat",
                "lon": "lon", "nav_status": "nav_status", "source": "source",
            },
        },
        "events": {
            "source": "api/events",
            "delivery": "new",
            "cursor": {"column": "received_at", "kind": "time", "param": "since"},
            "id": "id",
            "columns": {
                "mmsi": "mmsi", "kind": "kind", "severity": "severity", "time": "occurred_at",
                "lat": "lat", "lon": "lon",
            },
        },
        "sightings": {
            "source": "api/sightings",
            "delivery": "new",
            "cursor": {"column": "received_at", "kind": "time", "param": "since"},
            "id": "id",
            "columns": {"ship": "ship", "navy": "navy", "place": "place", "time": "seen_at"},
        },
        "tracked": {
            "source": "api/tracked",
            "delivery": "full",
            "when_missing": "keep",
            "columns": {
                "mmsi": "mmsi", "name": "name", "imo": "imo", "flag": "flag", "built": "built",
                "ship_type": "ship_type", "destination": "destination", "last_seen": "last_seen_at",
            },
        },
    },
}  # fmt: skip


def main() -> None:
    """Serve until Ctrl-C."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=9036)
    ap.add_argument("--ships", type=int, default=40)
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()
    with serve(World(a.ships, a.days), a.port) as url:
        print(f"{url}  user {USER}  password {PASSWORD}", flush=True)
        threading.Event().wait()


if __name__ == "__main__":
    main()
