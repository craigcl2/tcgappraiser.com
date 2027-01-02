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


def add_day(conn, day, prices):
    for product, price in prices.items():
        conn.execute("insert into prices (product_id, printing_id, price_date, market_price) values (%s, 10, %s, %s) "
                     "on conflict (product_id, printing_id, price_date) do update set market_price = excluded.market_price", (product, day, price))
    conn.execute("insert into import_runs (price_date, status) values (%s, 'succeeded')", (day,))


def loaded(target):
    return target.execute("select product_id, price_date::text, market_price::int from tcgplayer.prices order by 1, 2").fetchall()


def days(target):
    return [r[0] for r in target.execute("select price_date::text from tcgplayer.import_runs order by 1").fetchall()]


def test_the_first_copy_is_only_the_newest_successful_day(databases):
    source, target = databases
    for _ in range(2):                      # a second run replaces, never adds
        counts = site_db.copy_catalog(source, target)
        assert counts["price_date"] == "2026-01-02" and counts["prices"] == 1 and counts["cards"] == 1
    assert loaded(target) == [(1, "2026-01-02", 2)] and days(target) == ["2026-01-02"]


@pytest.fixture
def pair(server):
    """A fresh source with three days and a site holding only the newest."""
    schema = site_db.SCHEMA.read_text(encoding="utf-8")
    with psycopg.connect(f"{server}/postgres", autocommit=True) as c:
        for name in ("src2", "site2"):
            c.execute(f"drop database if exists {name} with (force)")
            c.execute(f"create database {name}")
    with psycopg.connect(f"{server}/src2", autocommit=True) as source, psycopg.connect(f"{server}/site2", autocommit=True) as target:
        source.execute(schema)
        source.execute("insert into sets (set_id, name, generation, sort_order) values (1, 'Fake Set', 1, 1), (2, 'Old Set', 1, 2)")
        source.execute("insert into cards (product_id, set_id, name) values (1, 1, 'Fakemon'), (2, 1, 'Mockachu'), (3, 2, 'Goner')")
        source.execute("insert into printings (printing_id, name) values (10, 'Holofoil')")
        for day, p in [("2026-01-01", 1), ("2026-01-02", 2), ("2026-01-03", 3)]:
            add_day(source, day, {1: p, 2: p * 10})
        site_db.create_schema(target, schema)
        site_db.copy_catalog(source, target)
        yield source, target


def test_new_days_are_added_and_missed_ones_caught_up(pair):
    source, target = pair
    add_day(source, "2026-01-04", {1: 4})
    add_day(source, "2026-01-05", {1: 5})
    assert site_db.copy_catalog(source, target)["days_added"] == 2
    assert days(target) == ["2026-01-03", "2026-01-04", "2026-01-05"]      # not the days before the first copy
    add_day(source, "2026-01-05", {1: 6})                                   # the downloader ran again that day
    assert site_db.copy_catalog(source, target)["days_added"] == 0
    assert (1, "2026-01-05", 6) in loaded(target) and len(days(target)) == 3


def test_catalog_changes_arrive_and_past_prices_stay(pair):
    source, target = pair
    source.execute("update cards set name = 'Fakemon ex' where product_id = 1")
    source.execute("delete from cards where product_id = 3")
    source.execute("delete from sets where set_id = 2")
    source.execute("insert into cards (product_id, set_id, name) values (4, 1, 'Newmon')")
    add_day(source, "2026-01-04", {1: 4, 4: 40})
    counts = site_db.copy_catalog(source, target)
    assert target.execute("select product_id, name from tcgplayer.cards order by 1").fetchall() == [
        (1, "Fakemon ex"), (2, "Mockachu"), (4, "Newmon")]
    assert target.execute("select count(*) from tcgplayer.sets").fetchone()[0] == 1
    assert counts["cards"] == 3 and (1, "2026-01-03", 3) in loaded(target)


def test_history_matches_the_source_and_can_be_repeated(pair, monkeypatch):
    source, target = pair
    source.execute("insert into prices (product_id, printing_id, price_date, market_price) values (1, 10, '2025-12-31', 9)")
    source.execute("insert into import_runs (price_date, status) values ('2025-12-31', 'failed')")     # a failed day stays out
    monkeypatch.setattr(site_db, "CHUNK", 1)
    assert site_db.copy_history(source, target, say=lambda m: None) == 2
    assert loaded(target) == [(1, "2026-01-01", 1), (1, "2026-01-02", 2), (1, "2026-01-03", 3),
                              (2, "2026-01-01", 10), (2, "2026-01-02", 20), (2, "2026-01-03", 30)]
    assert days(target) == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert site_db.copy_history(source, target) == 0


def test_an_interrupted_history_copy_carries_on(pair, monkeypatch):
    """It stops after one card, a card with a lower number arrives, then it runs again: nothing is skipped or doubled."""
    source, target = pair
    monkeypatch.setattr(site_db, "CHUNK", 2)

    def stop(message):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        site_db.copy_history(source, target, say=stop)
    assert days(target) == ["2026-01-03"]                                   # not offered until it is complete
    source.execute("insert into cards (product_id, set_id, name) values (0, 1, 'Zeromon')")
    source.execute("insert into prices (product_id, printing_id, price_date, market_price) values (0, 10, '2026-01-01', 7)")
    add_day(source, "2026-01-04", {1: 4})
    site_db.copy_catalog(source, target)
    site_db.copy_history(source, target, say=lambda m: None)
    assert days(target) == ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]
    assert loaded(target) == source.execute("select product_id, price_date::text, market_price::int from prices order by 1, 2").fetchall()


def test_history_can_start_later(pair):
    source, target = pair
    from datetime import date
    assert site_db.copy_history(source, target, since=date(2026, 1, 2), say=lambda m: None) == 1
    assert days(target) == ["2026-01-02", "2026-01-03"]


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
