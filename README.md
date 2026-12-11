# tcgappraiser.com

Upload a Pokémon TCG checklist workbook and see what the collection is worth. Early beta, runs locally.

> This product uses TCGplayer data but is not endorsed or certified by TCGplayer.

The checklist workbook is MasterEmerald's Pokémon TCG checklist.

## Running it

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Set up the database below, then start the server and open <http://localhost:8000>:

```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## The site database

The chat agent reads its own small PostgreSQL database: the card catalog, the newest day's prices and each user's cards. It needs the PostgreSQL server programs.

```powershell
.venv\Scripts\python tools\site_db.py init
.venv\Scripts\python tools\site_db.py refresh
```

`init` runs once and writes the connection settings to `.env`. `refresh` copies the newest prices from your local price database, which it only reads. After a reboot, run `site_db.py start`. After pulling database changes, run `site_db.py migrate`.

Uploads are written by a separate account that can change only the visitor's own rows. The chat account can only read.

Run the tests with `.venv\Scripts\python -m pytest`.

## Chat

After uploading, you can ask questions about your cards. The default model is Qwen3.5 9B in [Ollama](https://ollama.com) on this machine, so Ollama has to be running. Set `SITE_CHAT_MODEL` in `.env` to use another, for example `bedrock:qwen.qwen3-32b` (which also needs `AWS_BEARER_TOKEN_BEDROCK` and `AWS_REGION`).

The conversation is kept on the server in memory, so a restart clears it. Logs hold counts and timings only. Set `AGENT_LOG_CONTENT=1` to log questions and answers while debugging.

## Sample checklist

`web/sample/sample-checklist.xlsx` is what the "Try a sample collection" button uploads, and people can download it. It lists about 11,000 cards picked at random from the public catalog, favouring cheaper ones so the total looks like a real collection. It contains nothing from anyone's collection. To rebuild it after the catalog changes:

```powershell
.venv\Scripts\python tools\make_sample.py
```

## Layout

| Folder | Contents |
|---|---|
| `app/` | the web server, the checklist matcher (a copy of the one in `tcgplayer-prices`) and saved cards |
| `web/` | the page |
| `tools/` | sets up the site database and copies prices into it |
| `sql/` | the upload account and its rules |
| `data/` | set mapping, match corrections and the local database |

## Not done yet

- Sign-in (a browser cookie stands in for it), usage limits and hosting.
