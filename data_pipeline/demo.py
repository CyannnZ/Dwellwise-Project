"""Tiny synthetic SQL fixture; no pandas, downloads or production DB writes."""
import json
import sqlite3
from pathlib import Path


def create_fixture(path):
    path = Path(path)
    # Never truncate an existing database.
    if path.exists():
        raise FileExistsError('Choose a new fixture path')
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.executescript('''
        CREATE TABLE sources(source_id TEXT PRIMARY KEY,metadata TEXT);
        CREATE TABLE market_statistics(source_id TEXT,city TEXT,geography_id TEXT,geography_name TEXT,
            geography_level TEXT,borough TEXT,layout TEXT,metric TEXT,period_start TEXT,period_end TEXT,
            value REAL,moe REAL,unit TEXT,value_status TEXT);
        CREATE TABLE build_metadata(key TEXT PRIMARY KEY,value TEXT);
        ''')
        meta = {'id': 'streeteasy', 'reference': 'https://example.invalid/synthetic-fixture',
                'retrieved_at': '2026-11-18', 'files': [{'path': 'synthetic-fixture', 'sha256': 'demo-evidence-v1'}]}
        db.execute('INSERT INTO sources VALUES (?,?)', ('streeteasy', json.dumps(meta)))
        for metric, value, unit in [('medianAskingRent', 2600, 'USD/month'), ('rentalInventory', 50, 'listings_seen_during_month')]:
            db.execute('INSERT INTO market_statistics VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('streeteasy', 'New York City', 'borough|Queens', 'Queens', 'borough', 'Queens',
                        'Studio', metric, '2026-10', '2026-10', value, None, unit, 'reported'))
        db.execute('INSERT INTO build_metadata VALUES (?,?)', ('report', json.dumps({'lock_sha256': 'synthetic-demo-evidence-v1', 'data_mode': 'synthetic_fixture'})))
        db.commit()
    finally:
        db.close()
    return path
