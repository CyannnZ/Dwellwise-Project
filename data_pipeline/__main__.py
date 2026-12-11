import argparse
import json
from .build import ROOT,rebuild
from .fetch import refresh,verify_inputs,sha
from .store import DataStore
from .agent import build_agent_evidence


def main():
    p=argparse.ArgumentParser(description='Dwellwise public data: refresh online, rebuild offline, query locally')
    sub=p.add_subparsers(dest='command',required=True)
    f=sub.add_parser('refresh');f.add_argument('--as-of');f.add_argument('--only',nargs='+')
    b=sub.add_parser('rebuild');b.add_argument('--fetch-missing',action='store_true');b.add_argument('--output')
    sub.add_parser('verify');sub.add_parser('status')
    q=sub.add_parser('query',help='Raw research statistics; use evidence for agent answers');q.add_argument('--city',default='New York City');q.add_argument('--metric',default='medianAskingRent');q.add_argument('--layout',default='All');q.add_argument('--geography');q.add_argument('--limit',type=int,default=5)
    s=sub.add_parser('search');s.add_argument('question');s.add_argument('--city',default='New York City')
    e=sub.add_parser('evidence',help='Validated local agent evidence; no model or network')
    e.add_argument('--borough');e.add_argument('--layout',default='All');e.add_argument('--period')
    e.add_argument('--question',default='');e.add_argument('--city',default='New York City')
    e.add_argument('--locale',default='zh');e.add_argument('--retrieval-query');e.add_argument('--as-of')
    a=p.parse_args()
    if a.command=='evidence':
        print(json.dumps(build_agent_evidence(borough=a.borough,layout=a.layout,period=a.period,
            question=a.question,city=a.city,locale=a.locale,retrieval_query=a.retrieval_query,as_of=a.as_of),ensure_ascii=False,indent=2))
        return 0
    if a.command=='refresh':
        failed=refresh(ROOT,a.as_of,set(a.only) if a.only else None)
        print(json.dumps({'failed':failed}));return 1 if failed else 0
    if a.command=='rebuild':
        report=rebuild(ROOT,a.output,a.fetch_missing);print(json.dumps({'table_counts':report['table_counts'],'unavailable':report['unavailable']},indent=2));return 0
    if a.command=='verify':
        lock=json.loads((ROOT/'data/sources.lock.json').read_text(encoding='utf-8'));verify_inputs(ROOT,lock)
        from .build import validate
        store=DataStore()
        if store.status()['lock_sha256']!=sha(ROOT/'data/sources.lock.json'):
            raise ValueError('Source lock changed after the database build; rebuild before verifying this version.')
        with store.connect() as db:
            result=validate(db)
        print(json.dumps(result));return 0
    store=DataStore()
    result=store.status() if a.command=='status' else store.search_documents(a.question,a.city) if a.command=='search' else store.statistics(a.city,a.metric,a.layout,a.geography,a.limit)
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0


if __name__=='__main__':raise SystemExit(main())
