# tcgappraiser.com

Ask about Pokémon cards and their current and past prices in plain English, or upload a Pokémon TCG checklist workbook and see what the collection is worth. Early beta, live at <https://tcgappraiser.com>.

> This product uses TCGplayer data but is not endorsed or certified by TCGplayer.

The checklist workbook is MasterEmerald's Pokémon TCG checklist.

## How it works

- **Chat:** a tool-calling agent from a separate repository, [tcgappraise-agent](https://github.com/craigcl2/tcgappraise-agent). It looks prices up in the database, and every dollar amount in an answer is checked against what the tools returned. Asked for a chart, it draws a bar chart under the answer, and every value in it must also be a number the tools returned. The [design doc](https://github.com/craigcl2/tcgappraise-agent/blob/main/docs/design.md) covers the decisions and test results.
- **Checklist upload:** each card marked as owned is matched to its TCGplayer listing, then valued at the newest market price.
- **Card terms:** the `/glossary` page and the chat use the same written definitions.
- **Costs:** chat has a daily budget and limits per visitor, so nobody can run up the bill. The settings are in [deploy/README.md](deploy/README.md#limits).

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

The chat agent reads its own small PostgreSQL database: the card catalog, daily prices and each user's cards. It needs the PostgreSQL server programs.

```powershell
.venv\Scripts\python tools\site_db.py init
.venv\Scripts\python tools\site_db.py refresh
```

`init` runs once and writes the connection settings to `.env`. `refresh` adds the newest prices from your local price database, which it only reads. `history` copies the earlier days too, once; `--since 2026-09-01` copies fewer. Chat answers questions about past prices once at least 30 days are loaded. After a reboot, run `site_db.py start`. After pulling database changes, run `site_db.py migrate`.

Uploads are written by a separate account that can change only the visitor's own rows. The chat account can only read.

Run the tests with `.venv\Scripts\python -m pytest`.

## Chat

Anyone can ask about Pokémon cards without uploading. After uploading, they can also ask about their own cards. Off-topic questions get a fixed reply; that check is in the agent (`topic.py`). The default model is Qwen3.5 9B in [Ollama](https://ollama.com) on this machine, so Ollama has to be running. Set `SITE_CHAT_MODEL` in `.env` to use another, for example `bedrock:qwen.qwen3-32b` (which also needs `AWS_BEARER_TOKEN_BEDROCK` and `AWS_REGION`).

The conversation the model sees is kept on the server in memory, so a restart clears it. Questions and answers are also saved in the database for 30 days (`app.chat_log`), without the answers of visitors who have a saved collection. Visitors can delete theirs with "Delete my chats". The site deletes old ones itself, every hour. Logs hold counts and timings only. Set `AGENT_LOG_CONTENT=1` to log questions and answers while debugging.

## Sample checklist

`web/sample/sample-checklist.xlsm` is what the "Try a sample collection" button uploads, and people can download it. It is a MasterEmerald checklist workbook (v11.3) with about 10,000 cards marked: a real collection with 15,000 of its marks removed at random. It is built outside this repo; to replace it, copy the new workbook over this file.

## Layout

| Folder | Contents |
|---|---|
| `app/` | the web server, the checklist matcher (a copy of the one in `tcgplayer-prices`) and saved cards |
| `web/` | the pages |
| `tools/` | sets up the site database, copies prices into it, and reads usage numbers, messages and saved chats |
| `sql/` | the upload account and its rules |
| `data/` | set mapping, match corrections and the local database |
| `deploy/` | scripts and [instructions](deploy/README.md) for the live server |
| `tests/` | tests, run against a throwaway database |
