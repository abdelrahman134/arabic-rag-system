"""All seven SSB tables obey the role filter (the filter is part of the SQL)."""

from __future__ import annotations

import uuid
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, Document, DocumentVersion, Role, TableRecord, VersionStatus
from app.ingestion.stages.tables import duckdb_key
from app.services.storage import LocalStorage
from app.ssb.tables import load_ssb_tables
from app.understanding.execute import run
from app.understanding.layer import DATASETS
from app.understanding.meaning import Meaning
from app.understanding.store import open_store

SECRET_MMSI = "999000111"


@pytest.fixture
def world(tmp_path: Path) -> tuple[Session, LocalStorage]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = Session(engine)
    s.add_all([Role(id=1, name="reader"), Role(id=2, name="ssb")])
    s.flush()
    storage = LocalStorage(tmp_path)
    for n, d in enumerate(DATASETS.values()):
        doc = Document(
            id=uuid.uuid4(), document_key=d.document_key, title=d.name, roles=[s.get(Role, 2)]
        )
        v = DocumentVersion(
            id=uuid.uuid4(),
            document=doc,
            version_no=1,
            file_name=f"{d.name}.csv",
            file_type="csv",
            sha256=f"{n:064d}",
            size_bytes=1,
            storage_key="x",
            status=VersionStatus.READY,
            is_latest=True,
        )
        s.add_all([doc, v])
        s.flush()
        s.add(TableRecord(version_id=v.id, duckdb_table=f"v{n}_u1_t1"))
        path = storage.local_path(duckdb_key(v.id))
        path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(path))
        col = d.fields[d.time].column if d.time else "x"
        con.execute(f'CREATE TABLE u1_t1 (id VARCHAR, mmsi VARCHAR, "{col}" VARCHAR)')
        con.execute(
            "INSERT INTO u1_t1 VALUES (?, ?, '2026-11-05T00:00:00Z')", [d.name, SECRET_MMSI]
        )
        con.close()
    s.commit()
    return s, storage


@pytest.mark.parametrize("name", list(DATASETS))
def test_table_is_invisible_without_the_role(
    world: tuple[Session, LocalStorage], name: str
) -> None:
    s, storage = world
    m = Meaning(domain="vessel_data", dataset=name, metric="records").canonical()
    with open_store(s, [2], storage) as store:
        assert name in store.datasets
        assert run(m, store).rows[0]["value"] == 1
    for roles in ([1], []):
        with open_store(s, roles, storage) as store:
            assert not store.datasets
            assert store.index.identities == []
            assert run(m, store).status == "unavailable"


def test_cached_names_never_cross_roles(world: tuple[Session, LocalStorage]) -> None:
    s, storage = world
    with open_store(s, [2], storage) as store:
        assert SECRET_MMSI in store.index.by_id
    with open_store(s, [1], storage) as store:
        assert SECRET_MMSI not in store.index.by_id


def test_loader_reaches_all_seven_tables(world: tuple[Session, LocalStorage]) -> None:
    """Finding C: area contacts, AIS contacts and screening state were never loaded."""
    s, storage = world
    assert set(load_ssb_tables(s, [2], storage)) >= {
        "fixes",
        "vessels",
        "events",
        "sightings",
        "area_contacts",
        "ais_contacts",
        "screening",
    }
    assert load_ssb_tables(s, [1], storage) == {}


def test_store_cannot_write_or_read_other_files(world: tuple[Session, LocalStorage]) -> None:
    s, storage = world
    with open_store(s, [2], storage) as store:
        with pytest.raises(duckdb.Error):
            store.rows("SELECT * FROM read_csv('/etc/passwd')")
        with pytest.raises(duckdb.Error):
            store.rows("INSERT INTO v0.u1_t1 VALUES ('a','b','c')")
