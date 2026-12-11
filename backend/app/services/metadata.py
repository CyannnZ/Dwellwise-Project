"""Cache public month metadata by the on-disk warehouse version, never user state."""
from functools import lru_cache
from pathlib import Path
from backend.app.repositories.market import DataStore


@lru_cache(maxsize=8)
def _latest(path: str, modified_ns: int, size: int, inode: int):
    with DataStore(Path(path)).connect() as db:
        return db.execute("SELECT max(period_start) FROM market_statistics WHERE source_id='streeteasy' AND geography_level='borough'").fetchone()[0]


def latest_period(path: Path):
    info = path.stat()
    return _latest(str(path.resolve()), info.st_mtime_ns, info.st_size, info.st_ino)
