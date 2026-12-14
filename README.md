# tcgappraiser.com

Ask about Pokémon cards in plain English, look up current prices, or upload a Pokémon TCG checklist workbook and see what the collection is worth. Early beta, live at <https://tcgappraiser.com>.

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

Anyone can ask about Pokémon cards without uploading. After uploading, they can also ask about their own cards. Off-topic questions get a fixed reply; that check is in the agent (`topic.py`). The default model is Qwen3.5 9B in [Ollama](https://ollama.com) on this machine, so Ollama has to be running. Set `SITE_CHAT_MODEL` in `.env` to use another, for example `bedrock:qwen.qwen3-32b` (which also needs `AWS_BEARER_TOKEN_BEDROCK` and `AWS_REGION`).

The conversation the model sees is kept on the server in memory, so a restart clears it. Questions and answers are also saved in the database for 30 days (`app.chat_log`), without the answers of visitors who have a saved collection. Visitors can delete theirs with "Delete my chats". The site deletes old ones itself, every hour. Logs hold counts and timings only. Set `AGENT_LOG_CONTENT=1` to log questions and answers while debugging.

## Limits

So that someone hammering the site can't run up the bill. Counts are kept in the site database, per day on Pacific time, so restarting the server doesn't reset them.

| Setting in `.env` | Default | What it limits |
|---|---|---|
| `SITE_DAILY_BUDGET_USD` | 1 | Chat for everyone, worked out from the tokens the hosted model reports. When it is spent, chat rests until tomorrow; uploads and results keep working. |
| `SITE_VISITOR_QUESTIONS` | 30 | Questions per visitor per day |
| `SITE_ADDRESS_QUESTIONS` | 100 | Questions per internet address per day, so a script that drops its cookie can't spend the whole budget. Several people can share an address, so it is higher than the visitor limit. |
| `SITE_VISITOR_UPLOADS` | 10 | Uploads per visitor per day |
| `SITE_DAILY_UPLOADS` | 500 | Uploads for everyone, including visitors with no cookie |
| `SITE_PRICE_IN_PER_M`, `SITE_PRICE_OUT_PER_M` | 0.15, 0.60 | Dollars per million tokens for Qwen3 32B on Bedrock. From third-party listings, not checked against AWS's own page. |

The chat limits apply only to hosted models; a local model costs nothing. At 5,000 to 7,000 tokens in and 150 out, one question costs roughly $0.001, so $1 is around 1,000 questions. An off-topic question costs far less, about 300 tokens. Addresses are saved only as a scrambled stand-in, made with a key that is never stored, so a restart also resets the per-address counts.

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

## Hosting on AWS

One small Lightsail server runs everything: the site, its PostgreSQL database and the Caddy web server, which gets the HTTPS certificate by itself. The database is reachable from the server only. Your laptop reaches it through an SSH tunnel to copy prices. The server calls Bedrock for chat. Setup is once; after that, updating is one command.

Files for this are in `deploy/`: `server/` (what runs on the server), `push.ps1` (uploads the last commit and updates the server) and `refresh-remote.ps1` (the tunnel for database setup and the daily price copy). Both scripts take `-Server ubuntu@<ip>` and `-Key <path to the .pem file>`.

**1. Create the server.** In the AWS console, open Lightsail and create an instance: region Oregon (us-west-2), Linux/Unix, OS only, Ubuntu 24.04 LTS, the 2 GB plan (check the price on the page; about $12 a month when this was written). Download its SSH key. On the Networking tab, create a static IP, attach it, and make sure the firewall allows SSH, HTTP and HTTPS. Turn on automatic snapshots.

**2. Point the domain at it.** In Cloudflare DNS for tcgappraiser.com, add an `A` record for `@` with the static IP, and a `CNAME` for `www` pointing to `tcgappraiser.com`. Set both to "DNS only" (grey cloud), because the server gets its own certificate.

**3. Set a budget alert.** In AWS Billing, create a monthly cost budget of about $20 that emails you.

**4. Install the server software.** Commit your work first, then:

```powershell
deploy\push.ps1 -Server ubuntu@<ip> -Key <key.pem> -FirstTime
```

**5. Create the database.** Get the database admin password, and add it to this folder's `.env` (never commit that file):

```powershell
ssh -i <key.pem> ubuntu@<ip> sudo cat /root/pg-admin-password
```

```
REMOTE_ADMIN_DATABASE_URL=postgresql://postgres:<password>@127.0.0.1:5441/postgres
```

```powershell
deploy\refresh-remote.ps1 -Server ubuntu@<ip> -Key <key.pem> -Task remote-init
deploy\refresh-remote.ps1 -Server ubuntu@<ip> -Key <key.pem>
```

The first command creates the database and writes `data/server.env` (passwords for the site). The second copies the newest prices from your local database.

**6. Send the settings and add the Bedrock key.**

```powershell
deploy\push.ps1 -Server ubuntu@<ip> -Key <key.pem> -Env data\server.env
ssh -t -i <key.pem> ubuntu@<ip> sudo nano /opt/tcgappraiser/.env
```

Type the key after `AWS_BEARER_TOKEN_BEDROCK=`, save, and exit.

**7. Start the site.**

```powershell
deploy\push.ps1 -Server ubuntu@<ip> -Key <key.pem>
```

It prints `active` and `{"ok":true}` when the site is up. Open <https://tcgappraiser.com>; the certificate arrives within a minute of the DNS record resolving.

**Every day.** After the price downloader finishes, run `refresh-remote.ps1` without `-Task` (a Windows scheduled task is the easy way). The site picks up the new prices on its own, no restart.

**Every update.** Commit, then run `push.ps1` without extra options.

**Changing the Bedrock key.** `ssh -t -i <key.pem> ubuntu@<ip> sudo nano /opt/tcgappraiser/.env`, then `sudo systemctl restart tcgappraiser`. A restart clears in-progress chats.

**Looking at problems.** `sudo journalctl -u tcgappraiser -n 50` on the server. The agent's logs in `/opt/tcgappraiser/logs` hold counts and timings only.

**Backups.** The server writes a daily copy of the visitors' saved cards and chats to `/var/backups/tcgappraiser` (one file per weekday). Prices are rebuilt from your laptop.

**Visit counts.** Cloudflare Web Analytics (free, no cookies). In the Cloudflare dashboard, open Web Analytics, add the site `tcgappraiser.com` and copy the token from the snippet it shows. On the server add `SITE_ANALYTICS_TOKEN=<token>` to `/opt/tcgappraiser/.env` and restart the service; the front page then includes the counter. Leave it out to run without. `python tools/stats.py` (add `--remote` through the tunnel) shows per day how many visitors asked questions or uploaded, and the tokens used.

**Feedback.** The contact page (`/contact`) saves messages in the database, with a daily limit per visitor (5) and overall (100). Read them with `python tools/feedback.py` (add `--remote` through the tunnel); `--delete <id>` removes one. After pulling database changes run `python tools/site_db.py migrate` for the local database; `push.ps1` updates the server's.

**Saved chats.** Read them with `python tools/chats.py`, newest first. For the server's, run `refresh-remote.ps1` with `-Task chats`, which opens the tunnel. Add `--off-topic` or `--withheld` to the Python command to see only those.

**Price lookup.** The search box on the page (`/api/price`) uses the agent's card search on the site database. It calls no model and saves nothing.

**Known gaps.**
- Someone with many internet addresses can still use up the $1 a day for chat. Uploads are limited by cookie only, plus 500 a day for everyone.
- It runs as one process because chat conversations live in its memory.
- While the nightly copy runs, the catalog is locked for a few seconds to a minute and requests wait.
- Memory: on the development machine the site process peaked at 234 MB after a 25,000-card checklist upload, several sample uploads and chat. That is Windows, not the server, and PostgreSQL and the system need memory too, so start on 2 GB with the swap file and look again after some real use.
