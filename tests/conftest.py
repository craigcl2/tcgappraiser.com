"""A throwaway PostgreSQL server for the tests; the real databases are never touched."""
import socket
import subprocess

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from tools import site_db


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    base = tmp_path_factory.mktemp("pg")
    data = base / "data"
    initdb, pg_ctl = site_db._binary("initdb"), site_db._binary("pg_ctl")
    site_db._run([initdb, "-D", str(data), "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-sync"])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    site_db._run([pg_ctl, "-D", str(data), "-o", f"-p {port} -h 127.0.0.1", "-l", str(base / "log"), "-w", "start"])
    try:
        yield f"postgresql://postgres@127.0.0.1:{port}"
    finally:
        subprocess.run([pg_ctl, "-D", str(data), "-m", "immediate", "stop"], capture_output=True)


@pytest.fixture(scope="session")
def site(server):
    with psycopg.connect(f"{server}/postgres", autocommit=True) as c:
        c.execute("create database web")
    admin = f"{server}/web"
    with psycopg.connect(admin, autocommit=True) as c:
        site_db.create_schema(c, site_db.SCHEMA.read_text(encoding="utf-8"))
        c.execute("alter role app_reader login")
        c.execute("alter role app_writer login")
        c.execute("insert into tcgplayer.sets (set_id, name, generation, sort_order) values (1, 'Fake Set', 1, 1)")
        c.execute("insert into tcgplayer.cards (product_id, set_id, name, number) "
                  "values (1, 1, 'Fakemon', '1/2'), (2, 1, 'Mockachu', '2/2')")
        c.execute("insert into tcgplayer.printings (printing_id, name) values (10, 'Holofoil')")
        c.execute("insert into tcgplayer.prices (product_id, printing_id, price_date, market_price) "
                  "values (1, 10, '2026-01-02', 5), (2, 10, '2026-01-02', 7)")
        c.execute("insert into tcgplayer.import_runs (price_date, status) values ('2026-01-02', 'succeeded')")
    host = server.split("@")[1]
    return {"SITE_DATABASE_URL": f"postgresql://app_reader@{host}/web",
            "SITE_WRITER_DATABASE_URL": f"postgresql://app_writer@{host}/web", "admin": admin}


@pytest.fixture
def visitor(site, monkeypatch):
    for name in ("SITE_DATABASE_URL", "SITE_WRITER_DATABASE_URL"):
        monkeypatch.setenv(name, site[name])
    return lambda: TestClient(main.app)
