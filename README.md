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

## Limits

So that someone hammering the site can't run up the bill. Counts are kept in the site database, per day on Pacific time, so restarting the server doesn't reset them.

| Setting in `.env` | Default | What it limits |
|---|---|---|
| `SITE_DAILY_BUDGET_USD` | 1 | Chat for everyone, worked out from the tokens the hosted model reports. When it is spent, chat rests until tomorrow; uploads and results keep working. |
| `SITE_VISITOR_QUESTIONS` | 30 | Questions per visitor per day |
| `SITE_VISITOR_UPLOADS` | 10 | Uploads per visitor per day |
| `SITE_DAILY_UPLOADS` | 500 | Uploads for everyone, including visitors with no cookie |
| `SITE_PRICE_IN_PER_M`, `SITE_PRICE_OUT_PER_M` | 0.15, 0.60 | Dollars per million tokens for Qwen3 32B on Bedrock. From third-party listings, not checked against AWS's own page. |

The chat limits apply only to hosted models; a local model costs nothing. At about 3,000 tokens in and 200 out, one question costs roughly $0.0006, so $1 is around 1,800 questions. The limits don't use the visitor's address yet; that comes with hosting.

## Sample checklist

`web/sample/sample-checklist.xlsx` is what the "Try a sample collection" button uploads, and people can download it. It lists about 12,000 cards picked at random from the public catalog, favouring cheaper ones so the total looks like a real collection. It contains nothing from anyone's collection. To rebuild it after the catalog changes:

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
