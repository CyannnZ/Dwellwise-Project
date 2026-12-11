"""Immutable source-lock archive plus a rebuildable revision index in main DB."""
import hashlib
import json
from pathlib import Path


def archive_lock(root, lock_bytes=None):
    root = Path(root)
    content = lock_bytes if lock_bytes is not None else (root / 'data/sources.lock.json').read_bytes()
    payload = json.loads(content)
    assert isinstance(payload.get('sources'), list)
    revision = hashlib.sha256(content).hexdigest()
    target = root / 'data/source_revisions' / (revision + '.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() != content: raise ValueError('Revision content mismatch')
    else:
        with target.open('xb') as f: f.write(content)
    return revision


def populate_revision_index(db, root):
    db.execute('''CREATE TABLE IF NOT EXISTS source_revisions(
        lock_sha256 TEXT NOT NULL,source_id TEXT NOT NULL,source_revision TEXT NOT NULL,
        metadata TEXT NOT NULL,PRIMARY KEY(lock_sha256,source_id))''')
    for path in sorted((Path(root) / 'data/source_revisions').glob('*.json')):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != path.stem: raise ValueError('Corrupt archived lock')
        for source in json.loads(raw)['sources']:
            revision = hashlib.sha256(json.dumps(source.get('files', []),sort_keys=True).encode()).hexdigest()
            db.execute('INSERT OR IGNORE INTO source_revisions VALUES (?,?,?,?)',
                       (path.stem, source['id'], revision, json.dumps(source, ensure_ascii=False)))


def migrate_main_index(root):
    """Add revision metadata transactionally without replacing an open DB file."""
    import sqlite3
    from contextlib import closing
    root = Path(root)
    path = root / 'data/warehouse/dwellwise.sqlite3'
    if not path.is_file(): raise FileNotFoundError('Main warehouse missing')
    archive_lock(root)
    with closing(sqlite3.connect(path, timeout=20)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            populate_revision_index(db, root)
            report = json.loads(db.execute("SELECT value FROM build_metadata WHERE key='report'").fetchone()[0])
            report['table_counts']['source_revisions'] = db.execute('SELECT count(*) FROM source_revisions').fetchone()[0]
            report['revision_index_migration'] = 'v1'
            db.execute("UPDATE build_metadata SET value=? WHERE key='report'", (json.dumps(report, ensure_ascii=False),))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return report
