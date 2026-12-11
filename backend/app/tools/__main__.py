"""Export static developer schemas only; does not create a session or call tools."""
import argparse
import json
from pathlib import Path
from .registry import catalog


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, help='Destination for the full developer catalogue JSON')
    args = parser.parse_args(argv)
    rows = catalog()
    document = {'schema_version':'dwellwise.tool_catalog.v1', 'hosted_model_enabled':False,
                'live_search_enabled':'host_configured_only', 'availability_requires_host_context':True, 'entries':rows}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output':str(output.resolve()), 'entries':len(rows),
                      'model_candidates':sum(row['audience'] == 'model' for row in rows),
                      'workflow_steps':sum(row['audience'] == 'workflow' for row in rows)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
