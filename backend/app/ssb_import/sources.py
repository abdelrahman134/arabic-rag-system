"""The three kinds of source. All of them only read; each writes its rows to plain CSV files.

Every problem becomes an :class:`ImportFailed` with a code. The text of the original error is
never passed on, because it can hold the address, the user or the password.
"""

from __future__ import annotations

import csv
import gzip
import json
import logging
import shutil
import socket
import ssl
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import IO, Any, Protocol
from urllib.parse import urlsplit

import duckdb
import httpx2

from app.core.settings import SsbSettings
from app.ssb_import.config import ImportConfig, Table
from app.ssb_import.errors import ImportFailed

Tick = Callable[[int], None]  # called with the rows fetched so far; raises Cancelled
CSV_SUFFIXES = (".csv", ".csv.gz")
JSON_SUFFIXES = (".jsonl", ".jsonl.gz", ".json", ".json.gz")


class Fetched:
    """The raw rows of one table."""

    def __init__(self) -> None:
        """Nothing fetched yet."""
        self.files: list[Path] = []  # CSV files, in the order in which they arrived
        self.columns: list[str] = []
        self.rows = 0
        self.seen: dict[str, list[float]] = {}  # folder: files that are done -> [size, mtime]


class SourceAdapter(Protocol):
    """What an import needs from a source."""

    def fetch(
        self, name: str, t: Table, since: str | None, done: dict[str, Any], out: Path, tick: Tick
    ) -> Fetched:
        """Rows of ``t`` from ``since`` on (None: everything) as CSV files in ``out``."""
        ...

    def sample(self, name: str, t: Table, n: int) -> tuple[list[str], list[dict[str, Any]]]:
        """Column names and ``n`` rows, without storing anything."""
        ...


def _text(v: Any) -> Any:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, dict | list):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, datetime):
        return v.isoformat()
    return v


class _Writer:
    """Rows as dictionaries -> CSV files; a new file starts when new columns appear."""

    def __init__(self, out: Path, name: str, got: Fetched) -> None:
        self.out, self.name, self.got = out, name, got
        self.file: IO[str] | None = None
        self.cols: list[str] = []

    def write(self, rows: list[dict[str, Any]]) -> None:
        cols = list(dict.fromkeys([*self.cols, *(k for r in rows for k in r)]))
        if self.file is None or cols != self.cols:
            self.close()
            path = self.out / f"{self.name}-{len(self.got.files):04d}.csv"
            self.file = path.open("w", encoding="utf-8", newline="")
            self.cols = cols
            csv.writer(self.file).writerow(cols)
            self.got.files.append(path)
            self.got.columns = list(dict.fromkeys([*self.got.columns, *cols]))
        csv.writer(self.file).writerows([_text(r.get(c)) for c in cols] for r in rows)
        self.got.rows += len(rows)

    def close(self) -> None:
        if self.file:
            self.file.close()


# ------------------------------------------------------------------------------ HTTP
def _dig(data: Any, path: str) -> Any:
    for key in filter(None, path.split(".")):
        data = data.get(key) if isinstance(data, dict) else None
    return data


class HttpSource:
    """A JSON API. Only GET, only the one configured address, redirects are refused."""

    def __init__(self, cfg: ImportConfig, env: SsbSettings, wait: Callable[[float], None]) -> None:
        """``wait``: sleeps between two attempts."""
        self.cfg, self.env, self.wait = cfg.source, env, wait
        if not env.source_url:
            raise ImportFailed("not_configured", "SSB_SOURCE_URL")
        self.base = env.source_url.rstrip("/")
        self.host = urlsplit(self.base).netloc
        #: the gateway takes the connection; name and certificate stay those of the source
        self.to = self.base
        if env.source_via:
            self.to = urlsplit(self.base)._replace(netloc=env.source_via).geturl()

    def _client(self) -> httpx2.Client:
        for name in ("httpx2", "httpcore2"):  # they write the address of every request to the log
            logging.getLogger(name).setLevel(logging.WARNING)
        h = self.cfg.http
        secret = self.env.source_password.get_secret_value()
        auth = (self.env.source_user, secret) if h.auth == "basic" else None
        headers = {"Accept": "application/json", "Host": self.host}
        if h.auth == "bearer":
            headers["Authorization"] = f"Bearer {secret}"
        elif h.auth == "header":
            headers[h.auth_header] = secret
        return httpx2.Client(
            timeout=self.cfg.timeout_s,
            headers=headers,
            auth=auth,
            follow_redirects=False,
            trust_env=False,
            verify=ssl.create_default_context(cafile=self.env.source_ca_file or None),
        )

    def _get(self, c: httpx2.Client, path: str, params: dict[str, Any]) -> Any:
        last = ImportFailed("source_off")
        for attempt in range(self.cfg.retries + 1):
            if attempt:
                self.wait(min(60.0, 2.0**attempt))
            try:
                r = c.get(
                    f"{self.to}/{path.lstrip('/')}",
                    params=params or None,
                    extensions={"sni_hostname": urlsplit(self.base).hostname or ""},
                )
            except httpx2.TimeoutException:
                last = ImportFailed("source_slow")
                continue
            except httpx2.HTTPError:
                last = ImportFailed("source_off")
                continue
            if r.status_code in (401, 403):
                raise ImportFailed("source_login")
            if r.status_code == 429 or r.status_code >= 500:
                last = ImportFailed("source_error", f"HTTP {r.status_code}")
                continue
            if r.status_code != 200:
                raise ImportFailed("source_error", f"HTTP {r.status_code}")
            try:
                return r.json()
            except ValueError as e:
                raise ImportFailed("source_format") from e
        raise last

    def _pages(self, t: Table, since: str | None, size: int) -> Iterator[list[dict[str, Any]]]:
        p = self.cfg.http.paging
        params: dict[str, Any] = {}
        if since is not None and t.cursor and t.cursor.param:
            params[t.cursor.param] = since
        if p.size_param:
            params[p.size_param] = size
        at: Any = {"page": p.first, "offset": 0}.get(p.kind)
        path = t.source
        with self._client() as c:
            while True:
                if at is not None:
                    params[p.param] = at
                data = self._get(c, path, params)
                rows = _dig(data, self.cfg.http.rows)
                if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                    raise ImportFailed("source_format")
                yield rows
                if p.kind == "none" or not rows:
                    return
                if p.kind == "page":
                    at += 1
                elif p.kind == "offset":
                    at += len(rows)
                else:
                    before, at = at, _dig(data, p.next)
                    if not at or at == before:
                        return
                    if isinstance(at, str) and ("://" in at or at.startswith("/")):
                        at = self._same_host(at)
                        path, params, at = at, {}, None

    def _same_host(self, link: str) -> str:
        """The part of a "next" link after the base address; another address is refused."""
        there, here = urlsplit(link), urlsplit(self.base)
        if there.netloc and (there.scheme, there.netloc) != (here.scheme, here.netloc):
            raise ImportFailed("source_format", "next page at another address")
        path = there.path.removeprefix(here.path) if here.path else there.path
        return f"{path}?{there.query}" if there.query else path

    def fetch(
        self, name: str, t: Table, since: str | None, done: dict[str, Any], out: Path, tick: Tick
    ) -> Fetched:
        """All pages."""
        got = Fetched()
        w = _Writer(out, name, got)
        try:
            for rows in self._pages(t, since, self.cfg.http.paging.size):
                if rows:
                    w.write(rows)
                tick(got.rows)
        finally:
            w.close()
        return got

    def sample(self, name: str, t: Table, n: int) -> tuple[list[str], list[dict[str, Any]]]:
        """The first rows of the first page."""
        rows = next(self._pages(t, None, n), [])
        return list(dict.fromkeys(k for r in rows for k in r)), rows[:n]


# -------------------------------------------------------------------------- database
class DatabaseSource:
    """PostgreSQL, in a read-only transaction. (Another database needs its driver: see guide.)"""

    def __init__(self, cfg: ImportConfig, env: SsbSettings, wait: Callable[[float], None]) -> None:
        """``SSB_SOURCE_URL``: ``postgresql://host:port/database`` without user and password."""
        self.cfg, self.env, self.wait = cfg.source, env, wait
        self.zone = cfg.time_zone
        if not env.source_url:
            raise ImportFailed("not_configured", "SSB_SOURCE_URL")
        if urlsplit(env.source_url).scheme not in ("postgresql", "postgres"):
            raise ImportFailed("not_configured", "only PostgreSQL has a driver here")

    def _connect(self) -> Any:
        import psycopg

        last = ImportFailed("source_off")
        for attempt in range(self.cfg.retries + 1):
            if attempt:
                self.wait(min(60.0, 2.0**attempt))
            try:
                way: dict[str, Any] = {}
                if self.env.source_via:
                    gate, _, port = self.env.source_via.partition(":")
                    way = {"hostaddr": socket.gethostbyname(gate), "port": port}
                con = psycopg.connect(
                    self.env.source_url,
                    **way,
                    user=self.env.source_user or None,
                    password=self.env.source_password.get_secret_value() or None,
                    connect_timeout=max(2, int(self.cfg.timeout_s)),
                    options="-c default_transaction_read_only=on",
                )
                con.read_only = True
                return con
            except (psycopg.OperationalError, OSError) as e:
                if "password" in str(e) or "authentication" in str(e) or "role" in str(e):
                    raise ImportFailed("source_login") from None
                last = ImportFailed("source_off")
        raise last

    def _query(self, t: Table, since: str | None, n: int | None = None) -> Any:
        from psycopg import sql

        src = t.source.strip().rstrip(";")
        if src.lower().startswith("select"):
            rel: Any = sql.SQL("({})").format(sql.SQL(src))
        else:
            rel = sql.Identifier(*src.split("."))
        q = sql.SQL("SELECT * FROM {} AS s").format(rel)
        if t.cursor and since is not None:
            q += sql.SQL(" WHERE {} >= {}").format(
                sql.Identifier(t.cursor.column), sql.Literal(since)
            )
        if t.cursor and n is None:
            q += sql.SQL(" ORDER BY {}").format(sql.Identifier(t.cursor.column))
        if n is not None:
            q += sql.SQL(" LIMIT {}").format(sql.Literal(n))
        return q

    def _run(self, work: Callable[[Any], Any]) -> Any:
        import psycopg

        con = self._connect()
        try:
            from psycopg import sql

            # times without a zone are written and compared in the configured one
            con.execute(sql.SQL("SET LOCAL TIME ZONE {}").format(sql.Literal(self.zone)))
            return work(con)
        except psycopg.errors.UndefinedTable:
            raise ImportFailed("source_table") from None
        except psycopg.errors.UndefinedColumn:
            raise ImportFailed("column_missing", "cursor") from None
        except psycopg.errors.InsufficientPrivilege:
            raise ImportFailed("source_login") from None
        except psycopg.Error as e:
            raise ImportFailed("source_error", type(e).__name__) from None
        finally:
            con.rollback() if not con.closed else None
            con.close()

    def fetch(
        self, name: str, t: Table, since: str | None, done: dict[str, Any], out: Path, tick: Tick
    ) -> Fetched:
        """One ``COPY ... TO STDOUT``: fast, and one consistent picture of the table."""
        from psycopg import sql

        got = Fetched()
        path = out / f"{name}-0000.csv"

        def work(con: Any) -> None:
            q = self._query(t, since)
            got.columns = [d.name for d in con.execute(self._query(t, None, 0)).description or []]
            cur = con.cursor()
            with (
                path.open("wb") as f,
                cur.copy(sql.SQL("COPY ({}) TO STDOUT (FORMAT csv, HEADER)").format(q)) as copy,
            ):
                size = 0
                for block in copy:
                    f.write(block)
                    size += len(block)
                    if size > 4_000_000:
                        got.rows, size = got.rows + 1, 0
                        tick(0)
            got.rows = max(0, cur.rowcount)

        self._run(work)
        tick(got.rows)
        got.files = [path]
        return got

    def sample(self, name: str, t: Table, n: int) -> tuple[list[str], list[dict[str, Any]]]:
        """``LIMIT n``."""

        def work(con: Any) -> tuple[list[str], list[dict[str, Any]]]:
            cur = con.execute(self._query(t, None, n))
            cols = [d.name for d in cur.description or []]
            return cols, [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

        found: tuple[list[str], list[dict[str, Any]]] = self._run(work)
        return found


# ---------------------------------------------------------------------------- folder
class FolderSource:
    """Exported files: CSV, JSON or JSON lines (also .gz) and Parquet, in name order."""

    def __init__(self, cfg: ImportConfig, env: SsbSettings, wait: Callable[[float], None]) -> None:
        """``SSB_SOURCE_FOLDER``: where the other application puts its files."""
        self.cfg = cfg.source
        self.root = env.source_folder
        if not self.root.is_dir():
            raise ImportFailed("source_off")

    def _files(self, t: Table, done: dict[str, Any]) -> list[tuple[Path, list[float]]]:
        out = []
        for p in sorted(self.root.glob(t.source)):
            if not p.is_file() or p.name.startswith(".") or p.suffix in (".tmp", ".part"):
                continue
            s = p.stat()
            mark = [float(s.st_size), s.st_mtime]
            if done.get(p.name) != mark and time.time() - s.st_mtime >= self.cfg.settle_s:
                out.append((p, mark))
        if t.delivery == "full":
            out = out[-1:]  # each file is a complete copy: only the newest one counts
        return out

    def fetch(
        self, name: str, t: Table, since: str | None, done: dict[str, Any], out: Path, tick: Tick
    ) -> Fetched:
        """New and changed files, copied so that they cannot change while they are read."""
        got = Fetched()
        for i, (p, mark) in enumerate(self._files(t, done)):
            to = out / f"{name}-{i:04d}.csv"
            try:
                cols, n = self._csv(p, to)
            except (OSError, ValueError, duckdb.Error, EOFError):
                raise ImportFailed("file_broken", p.name) from None
            got.columns = list(dict.fromkeys([*got.columns, *cols]))
            got.files.append(to)
            got.rows += n
            got.seen[p.name] = mark
            tick(got.rows)
        return got

    @staticmethod
    def _csv(p: Path, to: Path) -> tuple[list[str], int]:
        if p.name.lower().endswith(CSV_SUFFIXES):
            with gzip.open(p, "rb") if p.suffix == ".gz" else p.open("rb") as a, to.open("wb") as b:
                shutil.copyfileobj(a, b)
        else:
            if p.name.lower().endswith(JSON_SUFFIXES):
                rel = "read_json_auto(?, sample_size=-1, maximum_object_size=16777216)"
            elif p.suffix.lower() == ".parquet":
                rel = "read_parquet(?)"
            else:
                raise ValueError("unknown file type")
            with duckdb.connect() as con:
                src = to.with_suffix(f".src{''.join(p.suffixes[-2:])}")
                shutil.copyfile(p, src)
                con.execute(
                    f"COPY (SELECT * FROM {rel}) TO '{to.as_posix()}' (HEADER)", [src.as_posix()]
                )
                src.unlink()
        with duckdb.connect() as con:
            cur = con.execute(f"SELECT * FROM {CSV} LIMIT 0", [[to.as_posix()]])
            cols = [d[0] for d in cur.description or []]
            n = con.execute(f"SELECT count(*) FROM {CSV}", [[to.as_posix()]]).fetchone()
        return cols, int(n[0]) if n else 0

    def sample(self, name: str, t: Table, n: int) -> tuple[list[str], list[dict[str, Any]]]:
        """The first rows of the newest file."""
        files = [p for p, _ in self._files(t, {})]
        if not files:
            return [], []
        import tempfile

        with tempfile.TemporaryDirectory() as d, duckdb.connect() as con:
            to = Path(d) / "s.csv"
            try:
                self._csv(files[-1], to)
                cur = con.execute(f"SELECT * FROM {CSV} LIMIT {int(n)}", [[to.as_posix()]])
            except (OSError, ValueError, duckdb.Error, EOFError):
                raise ImportFailed("file_broken", files[-1].name) from None
            cols = [x[0] for x in cur.description or []]
            return cols, [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


#: every column as text; a line with too few or too many values makes the file unreadable
CSV = "read_csv(?, all_varchar=true, header=true, union_by_name=true, delim=',', quote='\"')"


def source_for(
    cfg: ImportConfig, env: SsbSettings, wait: Callable[[float], None] = time.sleep
) -> SourceAdapter:
    """The adapter that the configuration names."""
    kinds: dict[str, Any] = {"http": HttpSource, "database": DatabaseSource, "folder": FolderSource}
    made: SourceAdapter = kinds[cfg.source.type](cfg, env, wait)
    return made
