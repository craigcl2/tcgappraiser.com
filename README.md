# tcgappraiser.com

Upload a Pokémon TCG checklist workbook and see what the collection is worth. Early beta, runs locally.

> This product uses TCGplayer data but is not endorsed or certified by TCGplayer.

The checklist workbook is MasterEmerald's Pokémon TCG checklist.

## Running it

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

The price snapshot (`data/snapshot.json.gz`) is not in the repo. Build it from a `tcgplayer-prices` checkout next to this folder, using a Python that has that project's requirements:

```powershell
python tools\build_snapshot.py
```

Then start the server and open <http://localhost:8000>:

```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## The site database

The chat agent reads its own small PostgreSQL database: the card catalog, the newest day's prices and each user's cards. It needs the PostgreSQL server programs.

```powershell
.venv\Scripts\python tools\site_db.py init
.venv\Scripts\python tools\site_db.py refresh
```

`init` runs once and writes the connection settings to `.env`. `refresh` copies the newest prices from your local price database, which it only reads. After a reboot, run `site_db.py start`.

Run the tests with `.venv\Scripts\python -m pytest`.

## Layout

| Folder | Contents |
|---|---|
| `app/` | the web server, the checklist matcher (a copy of the one in `tcgplayer-prices`) and the summary |
| `web/` | the page |
| `tools/` | builds the price snapshot and the site database |
| `data/` | set mapping, match corrections and the snapshot |

## Not done yet

- The chat agent ([tcgappraise-agent](https://github.com/craigcl2/tcgappraise-agent)) is not connected.
- Sign-in, per-user storage and hosting.
