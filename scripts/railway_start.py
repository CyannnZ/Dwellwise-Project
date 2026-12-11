"""Single-process hosted entry point. Run before importing the application."""
import os
from pathlib import Path

from data_pipeline.fetch import sha
from data_pipeline.store import DataStore
from scripts.railway_sources import ROOT, unpack


def prepare_market(root, archive):
    database = root / 'data/warehouse/dwellwise.sqlite3'
    revision = sha(root / 'data/sources.lock.json')
    if database.is_file() and DataStore(database).status()['lock_sha256'] == revision:
        return
    if not archive.is_file():
        raise RuntimeError('Upload sources.zip to the root of the Railway volume before deploying')
    from data_pipeline.build import rebuild
    unpack(root, archive)
    rebuild(root, include_history=False)


def start():
    import uvicorn
    from backend.app.core.site_access import site_password
    site_password()
    volume = Path('/persist')
    if os.getenv('RAILWAY_VOLUME_MOUNT_PATH') != str(volume) or not volume.is_dir():
        raise RuntimeError('Attach a Railway volume at /persist')
    # Only the initial volume setup needs root. No recursive chown of user files.
    import pwd
    account = pwd.getpwnam('dwellwise')
    for name in ('warehouse', 'private', 'runs'):
        directory = volume / name
        directory.mkdir(exist_ok=True)
        if directory.is_symlink():
            raise RuntimeError('Unexpected volume layout')
        os.chown(directory, account.pw_uid, account.pw_gid)
    archive = volume / 'sources.zip'
    if archive.is_file() and not archive.is_symlink():
        os.chown(archive, account.pw_uid, account.pw_gid)
    os.setgroups([])
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    os.environ['HOME'] = account.pw_dir
    os.environ['DWELLWISE_HOSTED'] = '1'
    for key in ('DWELLWISE_DATA_DB', 'DWELLWISE_PRIVATE_DB', 'DWELLWISE_TRACE_DIR',
                'DWELLWISE_ADMIN_PASSWORD', 'DWELLWISE_INVENTORY_PATH'):
        os.environ.pop(key, None)
    prepare_market(ROOT, archive)
    uvicorn.run('backend.app.main:app', host='0.0.0.0', port=int(os.environ['PORT']),
                workers=1, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    start()
