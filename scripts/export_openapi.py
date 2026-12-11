"""Export server contracts without starting a server or changing the warehouse."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.main import create_app


if __name__ == '__main__':
    target = ROOT / 'docs/api/openapi.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + '\n',
                      encoding='utf-8', newline='\n')
    print('Exported docs/api/openapi.json')
