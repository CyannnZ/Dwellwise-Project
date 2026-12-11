"""Actual supported warehouse scopes for model planning; fixed read-only SQL."""
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread
from ..repositories.market import DataStore

_catalog_lock = Lock()


@lru_cache(maxsize=4)
def _read(path,mtime,size):
    from data_pipeline.area_query import supported_areas
    AREAS = supported_areas(DataStore(Path(path)))
    with DataStore(Path(path)).connect() as db:
        rows=db.execute("""SELECT geography_name,layout,min(period_start) first_period,
            max(period_start) latest_period FROM market_statistics WHERE city='New York City'
            AND source_id='streeteasy' AND value IS NOT NULL
            GROUP BY geography_name,layout ORDER BY geography_name,layout""").fetchall()
    return {'city':'New York City','scopes':[{'area_id':r['geography_name'],'borough':AREAS[r['geography_name']][1],'layout':r['layout'],
        'first_period':r['first_period'][:7],'latest_period':r['latest_period'][:7]} for r in rows if r['geography_name'] in AREAS],
        'note':'Only these imported area/layout scopes are available. Date ranges do not guarantee every intervening month. Whole-unit medians are not room prices.'}


def market_metadata(path):
    stat=path.stat()
    # The first request may race startup. Run the warehouse scan only once.
    with _catalog_lock:
        return _read(str(path.resolve()),stat.st_mtime_ns,stat.st_size)


# Display names per interface language; the id is the warehouse city value.
CITY_NAMES={'New York City':{'zh':'纽约','en':'New York'}}


SUPPORTED_CITY='New York City'


@lru_cache(maxsize=4)
def _has_city(path,mtime,size):
    with DataStore(Path(path)).connect() as db:
        return db.execute('SELECT 1 FROM market_statistics WHERE city=? LIMIT 1',(SUPPORTED_CITY,)).fetchone() is not None


def current_city(path):
    """City of the supported market data, or None when the warehouse is unavailable.
    One-row check (opening a project must not wait for the full metadata scan, which took
    3-14 s cold). A future city picker replaces this default with the user's selection."""
    try:
        stat=path.stat()
        if not _has_city(str(path.resolve()),stat.st_mtime_ns,stat.st_size):
            return None
    except Exception:
        return None
    return {'id':SUPPORTED_CITY,'names':CITY_NAMES.get(SUPPORTED_CITY,{'en':SUPPORTED_CITY})}


def warm(path):
    """Read the market metadata once in the background at startup so the first advisor turn
    does not pay for it. Best effort: errors only leave the cache cold."""
    def run():
        try:
            from .metadata import latest_period
            from ..agent.loop import advisor_bundle
            latest_period(path)
            advisor_bundle()
            market_metadata(path)
        except Exception:pass
    Thread(target=run,name='market-metadata-warmup',daemon=True).start()
