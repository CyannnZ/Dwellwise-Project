"""Developer-approved skills. Only manifest entries with an approval record can be loaded."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def list_skills():
    """Read-only view for the local admin console: manifest entries with their full text."""
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    rows = []
    for entry in manifest['skills']:
        path = (ROOT / entry['file']).resolve()
        text = path.read_text(encoding='utf-8') if path.is_relative_to(ROOT) and path.is_file() else None
        rows.append({**entry, 'kind': entry.get('kind', 'prompt'), 'approved': bool(entry.get('approved_by') and entry.get('approved_at')),
                     'sha256': hashlib.sha256(text.encode()).hexdigest()[:12] if text else None, 'text': text})
    return rows


@lru_cache(maxsize=None)
def load_skill(skill_id):
    """Return (text, version, sha256 prefix). Raises if the skill is not approved in the manifest."""
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    entry = next((row for row in manifest['skills'] if row['id'] == skill_id), None)
    if entry is None or not entry.get('approved_by') or not entry.get('approved_at'):
        raise LookupError(f'Skill {skill_id} is not approved')
    path = (ROOT / entry['file']).resolve()
    if not path.is_relative_to(ROOT):
        raise LookupError('Skill file outside the skills directory')
    text = path.read_text(encoding='utf-8')
    return text, entry['version'], hashlib.sha256(text.encode()).hexdigest()[:12]
