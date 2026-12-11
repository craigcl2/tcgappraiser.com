"""Match an uploaded checklist workbook against the newest prices in the site database."""
import io
import threading
import zipfile
from collections import defaultdict

from . import matcher as mt

MAX_ENTRIES = 5_000               # a real checklist has about 1,200
MAX_UNZIPPED = 200 * 1024 * 1024  # and unzips to about 25 MB
MAX_ROWS = 50_000


class Prices:
    """The catalog and newest prices, loaded from the database and reused until a newer day arrives."""

    def __init__(self):
        self._lock = threading.Lock()
        self._loaded = None      # (price_date, TcgData, printing ids)

    def get(self, conn) -> tuple[mt.TcgData, dict]:
        day = conn.execute("select max(price_date) from tcgplayer.import_runs where status = 'succeeded'").fetchone()[0]
        with self._lock:
            if self._loaded is None or self._loaded[0] != day:
                self._loaded = (day, *self._load(conn, day))
            return self._loaded[1], self._loaded[2]

    @staticmethod
    def _load(conn, day):
        groups = [{"groupId": g, "name": n, "generation": gen} for g, n, gen in conn.execute(
            "select set_id, name, generation from tcgplayer.sets order by sort_order, set_id")]
        by_group = defaultdict(list)
        for pid, gid, name, number, url in conn.execute(
                "select product_id, set_id, name, number, url from tcgplayer.cards order by product_id"):
            by_group[gid].append({"productId": pid, "name": name, "number": number, "url": url})
        printing_ids = dict(conn.execute("select name, printing_id from tcgplayer.printings").fetchall())
        rows = []
        for r in conn.execute(
                "select p.product_id, pr.name, p.market_price, p.low_price, p.mid_price, p.high_price, "
                "p.direct_low_price from tcgplayer.prices p join tcgplayer.printings pr using (printing_id) "
                "where p.price_date = %s order by p.product_id, pr.display_order, pr.printing_id", (day,)):
            prices = [None if v is None else float(v) for v in r[2:]]
            rows.append({"productId": r[0], "subTypeName": r[1], **dict(zip(mt.PRICE_FIELDS, prices))})
        return mt.TcgData(groups, by_group, rows), printing_ids


def check_workbook(data: bytes) -> None:
    """Refuse anything that isn't a reasonably sized Excel file, before parsing it."""
    try:
        entries = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except zipfile.BadZipFile:
        raise ValueError("Please upload an Excel checklist (.xlsm or .xlsx).")
    if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_UNZIPPED:
        raise ValueError("That workbook is too large to be a checklist.")


def match(tcg: mt.TcgData, file) -> list:
    """Read a checklist (a path or file object; macros are never run) and match its cards."""
    cards, tab_order, _variants, _version = mt.read_checklist(file)
    if not cards:
        raise ValueError("No card tabs found – is this a MasterEmerald Pokémon TCG checklist?")
    if len(cards) > MAX_ROWS:
        raise ValueError("That workbook has too many rows to be a checklist.")
    return mt.match_cards(cards, tcg, mt.load_mapping(tcg, tab_order), mt.load_overrides())
