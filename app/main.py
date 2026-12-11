"""TCG Appraiser web app: serves the page and one endpoint that appraises an uploaded checklist."""

import io
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .analyze import Prices, analyze

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_UPLOAD = 15 * 1024 * 1024        # the checklist is about 4 MB

app = FastAPI(title="TCG Appraiser (beta)")
prices = Prices()                    # loaded once at startup


@app.post("/api/appraise")
async def appraise(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is too large (limit 15 MB).")
    if not data.startswith(b"PK"):   # .xlsx/.xlsm files are zip archives
        raise HTTPException(400, "Please upload an Excel checklist (.xlsm or .xlsx).")
    try:
        return analyze(prices, io.BytesIO(data))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(422, "Couldn't read that workbook. Is it a MasterEmerald Pokémon TCG checklist?")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
