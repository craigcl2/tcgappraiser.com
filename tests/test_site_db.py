"""The price copy and the site database's permissions, on a throwaway server with made-up cards."""
import psycopg
import pytest

from tools import site_db


@pytest.fixture(scope="module")
def databases(server):
    schema = site_db.SCHEMA.read_text(encoding="utf-8")
    with psycopg.connect(f"{server}/postgres", autocommit=True) as c:
        c.execute("create database source")
        c.execute("create database site")
    source = psycopg.connect(f"{server}/source", autocommit=True)
    target = psycopg.connect(f"{server}/site", autocommit=True)
    source.execute(schema)
    source.execute("insert into sets (set_id, name, generation, sort_order) values (1, 'Fake Set', 1, 1)")
    source.execute("insert into cards (product_id, set_id, name, number) values (1, 1, 'Fakemon', '1/1')")
    source.execute("insert into printings (printing_id, name) values (10, 'Holofoil')")
    for day, price in [("2026-01-01", 1), ("2026-01-02", 2)]:
        source.execute("insert into prices (product_id, printing_id, price_date, market_price) "
                       "values (1, 10, %s, %s)", (day, price))
        source.execute("insert into import_runs (price_date, status) values (%s, 'succeeded')", (day,))
    source.execute("insert into import_runs (price_date, status) values ('2026-01-03', 'failed')")
    site_db.create_schema(target, schema)
    yield source, target
    source.close()
    target.close()


def test_only_the_newest_successful_day_is_copied(databases):
    source, target = databases
    for _ in range(2):                      # a second run replaces, never adds
        counts = site_db.copy_catalog(source, target)
        assert counts["price_date"] == "2026-01-02" and counts["prices"] == 1 and counts["cards"] == 1
    rows = target.execute("select price_date::text, market_price from tcgplayer.prices").fetchall()
    assert rows == [("2026-01-02", 2)]
    assert target.execute("select count(*) from tcgplayer.import_runs").fetchone()[0] == 1


def test_chat_role_can_read_the_catalog_but_not_change_it(databases):
    source, target = databases
    site_db.copy_catalog(source, target)
    target.execute("set role app_reader")
    try:
        assert target.execute("select count(*) from tcgplayer.cards").fetchone()[0] == 1
        assert target.execute("select count(*) from tcgplayer.prices").fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            target.execute("delete from tcgplayer.prices")
    finally:
        target.execute("reset role")


def test_remote_init_builds_the_database_and_can_be_repeated(server, tmp_path):
    admin = f"{server}/postgres"
    out = tmp_path / "server.env"
    site_db.remote_init(admin, out)
    first = out.read_text(encoding="utf-8")
    site_db.remote_init(admin, out)                  # again: keeps the database, replaces the passwords
    second = out.read_text(encoding="utf-8")
    settings = dict(line.split("=", 1) for line in second.splitlines())
    assert settings["SITE_DATABASE_URL"].startswith("postgresql://app_reader:") and settings["SITE_DATABASE_URL"].endswith("/tcg_site")
    assert settings["SITE_WRITER_DATABASE_URL"].startswith("postgresql://app_writer:")
    assert settings["AGENT_LOG_CONTENT"] == "0" and "AWS_BEARER_TOKEN_BEDROCK" in settings
    assert first != second
    with psycopg.connect(f"{server}/tcg_site", autocommit=True) as c:
        assert c.execute("select to_regclass('app.usage_daily')").fetchone()[0] is not None
        logins = c.execute("select rolname from pg_roles where rolcanlogin and rolname like 'app_%' order by 1").fetchall()
    assert logins == [("app_reader",), ("app_writer",)]
