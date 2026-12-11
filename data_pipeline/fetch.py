"""Bounded download, immutable content-addressed files, pinned lock manifests."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import requests
from .sources import specifications, page_url

MAX_BYTES = 160 * 1024 * 1024


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''):
            h.update(b)
    return h.hexdigest()


def write_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    os.replace(tmp, path)


def download(root, url, session):
    raw = root/'data/external/raw'; raw.mkdir(parents=True, exist_ok=True)
    # One sequential worker. No unbounded retries or archive extraction.
    import tempfile
    fd, name = tempfile.mkstemp(prefix='download-', suffix='.part', dir=raw)
    os.close(fd); tmp = Path(name)
    try:
        with session.get(url, stream=True, timeout=(15, 60)) as response:
            response.raise_for_status()
            total = 0
            with tmp.open('wb') as f:
                for block in response.iter_content(1024*1024):
                    total += len(block)
                    if total > MAX_BYTES:
                        raise ValueError('Source exceeds bounded download size')
                    f.write(block)
            if not total:
                raise ValueError('Empty download')
            digest = sha(tmp); dest = raw/(digest+'.bin')
            if dest.exists():
                if sha(dest) != digest:
                    raise ValueError('Existing content-addressed file is corrupt')
                tmp.unlink()
            else:
                os.replace(tmp, dest)
            return dict(path=dest.relative_to(root).as_posix(), sha256=digest, bytes=total, url=url,
                        content_type=response.headers.get('Content-Type'), last_modified=response.headers.get('Last-Modified'))
    finally:
        if tmp.exists(): tmp.unlink()


def check_format(path, spec):
    import zipfile
    kind = spec['kind']
    if kind in ('streeteasy', 'gtfs'):
        if not zipfile.is_zipfile(path): raise ValueError('Expected ZIP, received another format')
        return
    if kind in ('hpd', 'li'):
        data = json.loads(path.read_text(encoding='utf-8'))
        rows = data if kind == 'hpd' else data.get('rows')
        if not isinstance(rows, list): raise ValueError('Expected row array')
        return rows
    with path.open(encoding='utf-8-sig') as f:
        first = f.read(500)
    if kind == 'zori' and not first.startswith('RegionID,'): raise ValueError('Expected Zillow CSV')
    if kind == 'acs' and not first.startswith('GEO_ID|'): raise ValueError('Expected ACS table, not HTML')
    if kind == 'acs_geo' and not first.startswith('FILEID|'): raise ValueError('Expected ACS geography table')
    if kind == 'document' and '<' not in first: raise ValueError('Expected HTML document')


def refresh(root, as_of=None, only=None):
    path = root/'data/sources.lock.json'
    previous = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'sources':[]}
    from .revisions import archive_lock
    if path.exists(): archive_lock(root)
    by_id = {s['id']:s for s in previous['sources']}
    session = requests.Session(); session.headers['User-Agent'] = 'Dwellwise-research-data/1.0'
    failed = []
    specs=specifications(as_of)
    if only and only-{s['id'] for s in specs}:raise ValueError('Unknown source IDs: '+', '.join(sorted(only-{s['id'] for s in specs})))
    for spec in specs:
        if only and spec['id'] not in only: continue
        print('Downloading '+spec['id'], flush=True)
        entry = dict(spec, retrieved_at=datetime.now(timezone.utc).isoformat(), files=[], status='downloaded', coverage_complete=True)
        try:
            if spec['kind'] in ('hpd', 'li'):
                entry['coverage_complete'] = False
                for page in range(spec['max_pages']):
                    f = download(root, page_url(spec, page*spec['page_size']), session)
                    rows = check_format(root/f['path'], spec)
                    entry['files'].append(f)
                    if len(rows) < spec['page_size']:
                        entry['coverage_complete'] = True
                        break
                entry['pagination_note'] = 'Ordered live endpoint; updates during pagination are possible. No-hit never proves no violations.'
                if not entry['coverage_complete']: entry['status'] = 'partial'
            else:
                f = download(root, spec['url'], session)
                check_format(root/f['path'], spec); entry['files'].append(f)
            by_id[spec['id']] = entry
        except (requests.RequestException, ValueError, OSError) as exc:
            failed.append(spec['id'])
            # Preserve a usable earlier snapshot, but never conceal a failed refresh.
            entry = by_id.get(spec['id'], dict(entry, files=[], status='unavailable'))
            entry['last_refresh_error'] = type(exc).__name__+': '+str(exc)[:300]
            by_id[spec['id']] = entry
            print('FAILED '+spec['id']+': '+entry['last_refresh_error'], flush=True)
    result = dict(schema_version=1, refreshed_at=datetime.now(timezone.utc).isoformat(), sources=list(by_id.values()))
    write_json(path, result)
    archive_lock(root)
    return failed


def verify_inputs(root, lock, fetch_missing=False):
    session = requests.Session(); session.headers['User-Agent']='Dwellwise-research-data/1.0'
    for source in lock['sources']:
        for f in source['files']:
            path = (root/f['path']).resolve()
            if not path.is_relative_to(root.resolve()): raise ValueError('Input outside repository')
            if not path.exists() and fetch_missing:
                got = download(root, f['url'], session)
                if got['sha256'] != f['sha256']:
                    raise ValueError(f"{source['id']}: upstream changed; exact rebuild refused. Run refresh for a new version, or restore original raw files.")
            if not path.is_file() or sha(path) != f['sha256']:
                raise ValueError(f"Missing/corrupt pinned source {source['id']}: {path}; use rebuild --fetch-missing or restore the raw archive.")
