"""
The website's own database: the card catalog, the newest day's prices and the per-user tables.

    python tools/site_db.py init      # once: create a private PostgreSQL server in data/pg
    python tools/site_db.py migrate   # after pulling changes: add or update accounts and rules
    python tools/site_db.py start     # after a reboot
    python tools/site_db.py refresh   # copy the newest prices from your local database
    python tools/site_db.py stop

    python tools/site_db.py remote-init      # the same, on the AWS server, through an SSH tunnel
    python tools/site_db.py remote-refresh   # (use deploy/refresh-remote.ps1, which opens the tunnel)

The source database is only read. The copy is one-way and replaces the previous day's prices.
Needs the PostgreSQL server programs and a tcgplayer-prices checkout next to this folder (for schema.sql).
"""
import argparse
import glob
import os
import secrets
import shutil
import subprocess
import tempfile
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
CLUSTER = ROOT / "data" / "pg"
SCHEMA = ROOT.parent / "tcgplayer-prices" / "schema.sql"
AGENT_ENV = ROOT.parent / "tcgappraise-agent" / ".env"
WRITER_SQL = ROOT / "sql" / "site_writer.sql"
DB_NAME = "tcg_site"
PORT = 5440
SERVER_ENV = ROOT / "data" / "server.env"      # settings to send to the server; holds passwords

LATEST = "(select max(price_date) from tcgplayer.import_runs where status = 'succeeded')"
# What the agent's tools read, in an order that satisfies the foreign keys. extended_data and
# image_url stay behind: no tool uses them and they are most of the size.
COPIES = [
    ("generations", ["generation", "region", "series"], ""),
    ("sets", ["set_id", "name", "abbreviation", "generation", "release_date", "sort_order", "is_supplemental"], ""),
    ("cards", ["product_id", "set_id", "name", "clean_name", "number", "rarity", "url"], ""),
    ("printings", ["printing_id", "name", "display_order"], ""),
    ("prices", ["product_id", "printing_id", "price_date", "market_price", "low_price", "mid_price", "high_price",
                "direct_low_price"], f"where price_date = {LATEST}"),
]


def copy_catalog(source: psycopg.Connection, target: psycopg.Connection) -> dict:
    """Replace the target's catalog and prices with the source's newest. All or nothing."""
    counts = {}
    with source.transaction(), target.transaction():
        source.execute("set transaction isolation level repeatable read read only")
        day = source.execute(f"select {LATEST}").fetchone()[0]
        if day is None:
            raise RuntimeError("The source database has no successful price import.")
        tables = ", ".join(f"tcgplayer.{t}" for t, _, _ in COPIES)
        target.execute(f"truncate {tables}, tcgplayer.import_runs")
        for table, columns, where in COPIES:
            cols = ", ".join(columns)
            with source.cursor().copy(f"copy (select {cols} from tcgplayer.{table} {where}) to stdout") as out, \
                    target.cursor().copy(f"copy tcgplayer.{table} ({cols}) from stdin") as into:
                for block in out:
                    into.write(block)
            counts[table] = target.execute(f"select count(*) from tcgplayer.{table}").fetchone()[0]
        target.execute("insert into tcgplayer.import_runs (price_date, status, finished_at) "
                       "values (%s, 'succeeded', now())", (day,))
    counts["price_date"] = str(day)
    return counts


def create_schema(conn: psycopg.Connection, schema_sql: str) -> None:
    """Catalog tables, then the agent's per-user tables, then let the chat role read the catalog."""
    with conn.transaction():
        conn.execute(schema_sql)
        conn.execute("set search_path to public")
        conn.execute((resources.files("collection_agent") / "sql" / "app_schema.sql").read_text(encoding="utf-8"))
        # schema.sql turns row-level security on with no rules, which hides every row from app_reader.
        for table in [t for t, _, _ in COPIES] + ["import_runs"]:
            conn.execute(f"create policy chat_reads on tcgplayer.{table} for select to app_reader using (true)")
        conn.execute(WRITER_SQL.read_text(encoding="utf-8"))


def _binary(name: str) -> str:
    found = shutil.which(name) or next(iter(sorted(
        glob.glob(rf"C:\Program Files\PostgreSQL\*\bin\{name}.exe"), reverse=True)), None)
    if not found:
        raise SystemExit(f"Can't find {name}. Install PostgreSQL, or add its bin folder to PATH.")
    return found


def _run(args: list) -> None:
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)


def _running() -> bool:
    return subprocess.run([_binary("pg_ctl"), "-D", str(CLUSTER), "status"], capture_output=True).returncode == 0


def start() -> None:
    if not CLUSTER.exists():
        raise SystemExit("No database yet. Run: python tools/site_db.py init")
    if not _running():
        _run([_binary("pg_ctl"), "-D", str(CLUSTER), "-o", f"-p {PORT} -h 127.0.0.1",
              "-l", str(CLUSTER / "server.log"), "-w", "start"])
    print(f"Site database is running on port {PORT}.")


def stop() -> None:
    if CLUSTER.exists() and _running():
        _run([_binary("pg_ctl"), "-D", str(CLUSTER), "-m", "fast", "stop"])
    print("Site database is stopped.")


def init() -> None:
    if CLUSTER.exists():
        raise SystemExit(f"{CLUSTER} already exists. Delete it yourself to start over.")
    if not SCHEMA.exists():
        raise SystemExit(f"Can't find {SCHEMA}.")
    admin, reader = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    CLUSTER.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        pwfile = Path(tmp) / "pw"
        pwfile.write_text(admin, encoding="utf-8")
        _run([_binary("initdb"), "-D", str(CLUSTER), "-U", "postgres", "-A", "scram-sha-256",
              "--pwfile", str(pwfile), "-E", "UTF8"])
    base = f"@127.0.0.1:{PORT}"
    lines = [f"SITE_ADMIN_DATABASE_URL=postgresql://postgres:{admin}{base}/{DB_NAME}",
             f"SITE_DATABASE_URL=postgresql://app_reader:{reader}{base}/{DB_NAME}"]
    _save_settings(lines)
    start()
    with psycopg.connect(f"postgresql://postgres:{admin}{base}/postgres", autocommit=True) as conn:
        conn.execute(f"create database {DB_NAME}")
    with psycopg.connect(_setting("SITE_ADMIN_DATABASE_URL"), autocommit=True) as conn:
        create_schema(conn, SCHEMA.read_text(encoding="utf-8"))
        # The password is generated above from URL-safe characters only.
        conn.execute(f"alter role app_reader login password '{reader}'")
    migrate()
    print(f"Created database {DB_NAME}. Connection settings are in {ENV_FILE.name}.")


def _save_settings(lines: list[str]) -> None:
    names = tuple(ln.split("=")[0] + "=" for ln in lines)
    kept = [ln for ln in (ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else [])
            if not ln.startswith(names)]
    ENV_FILE.write_text("\n".join(kept + lines) + "\n", encoding="utf-8")


def migrate() -> None:
    """Bring an existing database up to date: the upload account and its rules."""
    start()
    password = secrets.token_urlsafe(24)
    with psycopg.connect(_setting("SITE_ADMIN_DATABASE_URL"), autocommit=True) as conn:
        conn.execute(WRITER_SQL.read_text(encoding="utf-8"))
        # Generated here from URL-safe characters only.
        conn.execute(f"alter role app_writer login password '{password}'")
    _save_settings([f"SITE_WRITER_DATABASE_URL=postgresql://app_writer:{password}@127.0.0.1:{PORT}/{DB_NAME}"])
    print("Database is up to date.")


def _setting(name: str) -> str:
    value = os.environ.get(name) or dotenv_values(ENV_FILE).get(name)
    if not value:
        raise SystemExit(f"{name} is not set. Run init, or add it to {ENV_FILE.name}.")
    return value


def refresh(target_url: str | None = None) -> None:
    source_url = (os.environ.get("SOURCE_DATABASE_URL") or dotenv_values(ENV_FILE).get("SOURCE_DATABASE_URL")
                  or dotenv_values(AGENT_ENV).get("AGENT_DATABASE_URL"))
    if not source_url:
        raise SystemExit("Set SOURCE_DATABASE_URL in .env to your local price database.")
    target_url = target_url or _setting("SITE_ADMIN_DATABASE_URL")
    if urlsplit(source_url)[1:3] == urlsplit(target_url)[1:3]:
        raise SystemExit("Source and target are the same database.")
    with psycopg.connect(source_url, autocommit=True) as source, \
            psycopg.connect(target_url, autocommit=True) as target:
        counts = copy_catalog(source, target)
    print("Copied " + ", ".join(f"{k}: {v}" for k, v in counts.items()))


def _remote_url(database: str) -> str:
    """The server's PostgreSQL, as seen through the SSH tunnel: REMOTE_ADMIN_DATABASE_URL in .env."""
    return urlsplit(_setting("REMOTE_ADMIN_DATABASE_URL"))._replace(path=f"/{database}").geturl()


def remote_init(admin_url: str | None = None, out: Path | None = None) -> None:
    """Create the site database on the server and write the settings file the server needs.

    Safe to run again: an existing database keeps its data and gets the latest rules, and the
    passwords are replaced, so send the new settings file to the server afterwards.
    """
    admin_url = admin_url or _remote_url("postgres")
    out = out or SERVER_ENV
    with psycopg.connect(admin_url, autocommit=True) as conn:
        if not conn.execute("select 1 from pg_database where datname = %s", (DB_NAME,)).fetchone():
            conn.execute(f"create database {DB_NAME}")
    reader, writer = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    with psycopg.connect(urlsplit(admin_url)._replace(path=f"/{DB_NAME}").geturl(), autocommit=True) as conn:
        if conn.execute("select to_regclass('tcgplayer.cards')").fetchone()[0] is None:
            if not SCHEMA.exists():
                raise SystemExit(f"Can't find {SCHEMA}.")
            create_schema(conn, SCHEMA.read_text(encoding="utf-8"))
        else:
            conn.execute(WRITER_SQL.read_text(encoding="utf-8"))
        # Generated above from URL-safe characters only.
        conn.execute(f"alter role app_reader login password '{reader}'")
        conn.execute(f"alter role app_writer login password '{writer}'")
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        f"SITE_DATABASE_URL=postgresql://app_reader:{reader}@127.0.0.1:5432/{DB_NAME}\n"
        f"SITE_WRITER_DATABASE_URL=postgresql://app_writer:{writer}@127.0.0.1:5432/{DB_NAME}\n"
        "SITE_CHAT_MODEL=bedrock:qwen.qwen3-32b\nAWS_REGION=us-west-2\nAGENT_LOG_CONTENT=0\n"
        "AWS_BEARER_TOKEN_BEDROCK=\n", encoding="utf-8")
    print(f"Database {DB_NAME} is ready on the server. Settings for it are in {out}.")


def remote_refresh() -> None:
    refresh(_remote_url(DB_NAME))


def main():
    commands = {"init": init, "migrate": migrate, "start": start, "stop": stop, "refresh": refresh,
                "remote-init": remote_init, "remote-refresh": remote_refresh}
    ap = argparse.ArgumentParser(description="The website's database.")
    ap.add_argument("command", choices=list(commands))
    commands[ap.parse_args().command]()


if __name__ == "__main__":
    main()
