"""Read-only source access and a small, reproducible SQLite snapshot."""
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
MAX_ROWS = 200_000
COLUMNS = (
    "listing_id", "city", "bedrooms", "rent", "rent_min", "rent_max",
    "rent_basis", "property_id", "granularity", "currency", "scraped_at",
    "source_url", "historical", "created", "source_label", "rental_scope",
)
NUMERIC = {"bedrooms", "rent", "rent_min", "rent_max"}


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def normalize_row(raw):
    """Keep only data fields needed for aggregate explanations; never ad prose."""
    result = {key: raw.get(key) for key in COLUMNS}
    result["listing_id"] = str(raw.get("listing_id") or raw.get("record_id") or "")
    result["city"] = str(raw.get("city") or "Unknown")
    result["granularity"] = str(raw.get("granularity") or "unknown")
    result["source_label"] = str(raw.get("source_label") or raw.get("fact_source") or "Imported listing snapshot")
    result["historical"] = raw.get("historical") in (True, 1, "1", "true")
    for key in NUMERIC:
        result[key] = _number(result[key])
    return result


def load_listings(path):
    """Read a fixed allowlist of fields. Missing paths do not create databases."""
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Database does not exist: {path}")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only = ON")
            columns = {r[1] for r in db.execute("PRAGMA table_info(listings)")}
            if not {"listing_id", "city", "granularity", "currency"} <= columns:
                raise ValueError("Expected a listings table with listing_id, city, granularity and currency.")
            selected = [c for c in COLUMNS if c in columns]
            if "source_label" not in columns and "fact_source" in columns:
                selected.append("fact_source")
            sql = "SELECT " + ",".join('"' + c + '"' for c in selected) + " FROM listings LIMIT ?"
            db.row_factory = sqlite3.Row
            rows = [normalize_row(dict(r)) for r in db.execute(sql, (MAX_ROWS + 1,))]
    except sqlite3.Error as exc:
        raise ValueError(f"Could not read the listing snapshot: {exc}") from exc
    if len(rows) > MAX_ROWS:
        raise ValueError(f"Snapshot exceeds the {MAX_ROWS:,}-record MVP limit; narrow it before importing.")
    return rows


def _write_snapshot(rows, target):
    target = Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"Snapshot already exists; choose a new target: {target}")
    with closing(sqlite3.connect(target)) as db:
        definition = ",".join('"' + c + '" ' + ("REAL" if c in NUMERIC else "INTEGER" if c == "historical" else "TEXT") for c in COLUMNS)
        db.execute("CREATE TABLE listings (" + definition + ")")
        db.executemany("INSERT INTO listings VALUES (" + ",".join("?" for _ in COLUMNS) + ")",
                       [tuple(row.get(c) for c in COLUMNS) for row in rows])
        db.commit()
    return target


def bootstrap_snapshot(source_path, target_path):
    """Copy selected source fields without writing to the source database."""
    source, target = Path(source_path).resolve(), Path(target_path).resolve()
    if source == target:
        raise ValueError("Source and target must be different files.")
    return _write_snapshot(load_listings(source), target)


def default_database():
    """Use the only configured official warehouse; no historical fallback."""
    from .store import database_path
    return database_path()


def filter_rows(rows, city, bedrooms=None, granularity="floorplan"):
    """Filtering is application-owned and exact; model text is never SQL."""
    return [r for r in rows if r.get("city") == city
            and r.get("granularity") == granularity
            and (bedrooms is None or r.get("bedrooms") == bedrooms)]
