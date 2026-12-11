"""Download public NYC inputs and a portable JDK; no account or service keys.

Run explicitly, never during application startup. Bulk artifacts stay ignored.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.request
import zipfile

from data_pipeline.tracing import digest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/routing/nyc'
CACHE = ROOT / '.cache/r5py'
SOURCES = {
    'newyork.osm.pbf': 'https://download.bbbike.org/osm/bbbike/NewYork/NewYork.osm.pbf',
    **{f'{name}.gtfs.zip': f'https://rrgtfsfeeds.s3.amazonaws.com/gtfs_{code}.zip'
       for name, code in [('subway','subway'), ('manhattan_bus','m'), ('brooklyn_bus','b'),
                          ('queens_bus','q'), ('bronx_bus','bx'), ('staten_island_bus','si'),
                          ('mta_bus','busco')]},
}


def download(url, path, expected=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + '.part')
    started = datetime.now(timezone.utc).isoformat()
    request = urllib.request.Request(url, headers={'User-Agent':'Dwellwise-NYC-Routing-Validation/1.0'})
    with urllib.request.urlopen(request, timeout=90) as response, partial.open('wb') as target:
        total = 0
        while chunk := response.read(1024 * 1024):
            target.write(chunk)
            total += len(chunk)
            if total > 600 * 1024**2:
                raise ValueError('download_size_limit')
        metadata = {'source_url':url, 'retrieved_at':started, 'bytes':total,
                    'last_modified':response.headers.get('Last-Modified')}
    actual = digest(partial)
    if expected and actual.lower() != expected.lower():
        raise ValueError('download_checksum_mismatch')
    partial.replace(path)
    return dict(metadata, sha256=actual)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--jdk', action='store_true')
    parser.add_argument('--data', action='store_true')
    args = parser.parse_args()
    if args.jdk:
        CACHE.mkdir(parents=True, exist_ok=True)
        url = 'https://aka.ms/download-jdk/microsoft-jdk-21.0.13.1-windows-x64.zip'
        with urllib.request.urlopen(url + '.sha256sum.txt', timeout=45) as response:
            checksum = response.read().decode().split()[0]
        archive = CACHE / 'microsoft-jdk-21.zip'
        metadata = download(url, archive, checksum)
        target = CACHE / 'java'
        target.mkdir(exist_ok=True)
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                destination = (target / item.filename).resolve()
                if not destination.is_relative_to(target.resolve()):
                    raise ValueError('unsafe_archive_path')
            z.extractall(target)
        metadata['version'] = 'Microsoft OpenJDK 21.0.13.1'
        (CACHE/'jdk-manifest.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
        print('JDK ready:', metadata['version'], flush=True)
        jar = download('https://github.com/r5py/r5/releases/download/v7.5.1-r5py/r5-v7.5.1-r5py-all.jar',
                       CACHE / 'r5.jar', 'd50be106cadd7b636cfc0e209052767d7df570629f79fdf98ecd5cf5d2d89be7')
        (CACHE/'r5-manifest.json').write_text(json.dumps(jar, indent=2), encoding='utf-8')
    if args.data:
        DATA.mkdir(parents=True, exist_ok=True)
        manifest_file = DATA / 'sources.json'
        manifest = json.loads(manifest_file.read_text()) if manifest_file.exists() else {}
        for name, url in SOURCES.items():
            path = DATA / name
            if path.exists() and name in manifest and digest(path) == manifest[name]['sha256']:
                print('Verified existing:', name, flush=True)
                continue
            metadata = download(url, path)
            if name.endswith('.zip'):
                with zipfile.ZipFile(path) as z:
                    if z.testzip():
                        raise ValueError('corrupt_gtfs_archive')
                    if not {'stops.txt','trips.txt','stop_times.txt','routes.txt'}.issubset(z.namelist()):
                        raise ValueError('incomplete_gtfs_archive')
            manifest[name] = metadata
            manifest_file.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
            print('Downloaded:', name, metadata['bytes'], flush=True)


if __name__ == '__main__':
    main()
