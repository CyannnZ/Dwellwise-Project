"""Temporary evaluation warehouses. Never writes to the production database."""
import json
from pathlib import Path
import sqlite3

from backend.app.core.config import ROOT

SCHEMA = ROOT/'docs/main_database/schema.sql'
FIXTURES = Path(__file__).with_name('fixtures')/'markets.json'
# Small reference tables copied read-only so evidence keeps real source metadata.
COPIED = ('build_metadata', 'sources', 'source_revisions', 'documents', 'document_chunks')
BOROUGH_OF = {'Astoria': 'Queens', 'Long Island City': 'Queens', 'Sunnyside': 'Queens'}


def markets():
    return json.loads(FIXTURES.read_text(encoding='utf-8'))['markets']


def geography_id(row):
    if row['level'] == 'borough':
        return f"borough|{row['area']}|{row['area']}"
    if row['level'] == 'city':
        return 'city||NYC'
    return f"neighborhood|{BOROUGH_OF[row['area']]}|{row['area']}"


def build(name, target, production):
    """Create `target` from the schema plus the named synthetic market rows."""
    rows = markets()[name]['rows']
    target = Path(target)
    if target.exists():
        target.unlink()
    db = sqlite3.connect(target)
    try:
        db.executescript(SCHEMA.read_text(encoding='utf-8'))
        # Only SELECTs run against the attached production file.
        db.execute('ATTACH DATABASE ? AS prod', (str(Path(production)),))
        for table in COPIED:
            db.execute(f'INSERT INTO main.{table} SELECT * FROM prod.{table}')
        db.execute('INSERT INTO document_search(chunk_id,city,text) SELECT chunk_id,city,text FROM main.document_chunks')
        db.commit()
        db.execute('DETACH DATABASE prod')
        db.executemany('''INSERT INTO market_statistics(source_id,city,geography_id,geography_name,geography_level,borough,
            layout,metric,period_start,period_end,value,moe,unit,value_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            [('streeteasy', 'New York City', geography_id(row), row['area'], row['level'],
              row['area'] if row['level'] == 'borough' else BOROUGH_OF.get(row['area'], ''),
              row['layout'], row['metric'], row['period'], row['period'], row['value'], None,
              'USD/month' if row['metric'] == 'medianAskingRent' else 'listings_seen_during_month', 'reported') for row in rows])
        db.commit()
    finally:
        db.close()
    return target
