"""Pack only hash-locked public inputs for a Railway volume. Never read a database."""
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[1]


def inputs(root):
    lock = json.loads((root / 'data/sources.lock.json').read_text(encoding='utf-8'))
    files = {}
    for source in lock['sources']:
        for item in source['files']:
            digest = item['sha256']
            if not re.fullmatch('[0-9a-f]{64}', digest) or item['path'] != f'data/external/raw/{digest}.bin':
                raise ValueError('Unexpected public source path')
            files[digest] = root / item['path']
    return files


def pack(root, output):
    files = inputs(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, 'x', compression=ZIP_DEFLATED) as bundle:
        for digest, path in files.items():
            if path.resolve() != path:
                raise ValueError('Source must not be a link')
            data = path.read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError('Public input does not match the lock')
            bundle.writestr(digest, data)
    print(f'{len(files)} verified inputs, {output.stat().st_size} bytes: {output}')


def unpack(root, bundle_path):
    """Only publish individually verified bytes at paths derived from the repository lock."""
    with ZipFile(bundle_path) as bundle:
        for digest, path in inputs(root).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(digest) as source, NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    h = sha256()
                    while block := source.read(1024 * 1024):
                        if tmp.tell() + len(block) > 160 * 1024 * 1024:
                            raise ValueError('Public input too large')
                        h.update(block)
                        tmp.write(block)
                    if h.hexdigest() != digest:
                        raise ValueError('Public input does not match the lock')
                    tmp.close()
                    temp.replace(path)
                finally:
                    tmp.close()
                    temp.unlink(missing_ok=True)


if __name__ == '__main__':
    pack(ROOT, ROOT / 'runs/railway/sources.zip')
