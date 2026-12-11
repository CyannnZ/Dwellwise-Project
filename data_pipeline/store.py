"""Single read-only data entry point; fixed queries and source-aware retrieval."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

ROOT=Path(__file__).resolve().parents[1]


def database_path():
    path=Path(os.getenv('DWELLWISE_DATA_DB',str(ROOT/'data/warehouse/dwellwise.sqlite3'))).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError('Unified data warehouse missing. Run python -m data_pipeline rebuild --fetch-missing; see docs/DATA_PIPELINE.md. Expected '+str(path))
    return path


class DataStore:
    def __init__(self,path=None):self.path=Path(path).resolve() if path else database_path()
    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');yield db
    def status(self):
        with self.connect() as db:return json.loads(db.execute("SELECT value FROM build_metadata WHERE key='report'").fetchone()[0])
    def statistics(self,city,metric='medianAskingRent',layout='All',geography=None,limit=1000):
        # Research accessor; agents must use market_evidence for current-market claims.
        if not 1<=limit<=10000:raise ValueError('Limit must be 1–10000')
        with self.connect() as db:
            rows=db.execute('''SELECT * FROM market_statistics WHERE city=? AND metric=? AND layout=?
                AND (? IS NULL OR geography_name=?) ORDER BY period_start DESC,geography_name LIMIT ?''',
                (city,metric,layout,geography,geography,limit)).fetchall()
            return [dict(r) for r in rows]
    def latest_statistics(self,city,metric='medianAskingRent',layout='All'):
        # Shared latest published period, not each area's different last non-null date.
        with self.connect() as db:
            return [dict(r) for r in db.execute('''SELECT * FROM market_statistics WHERE city=? AND metric=? AND layout=?
                AND period_start=(SELECT max(period_start) FROM market_statistics WHERE city=? AND metric=? AND layout=?)
                ORDER BY geography_name''',(city,metric,layout,city,metric,layout))]
    def search_documents(self,question,city,limit=5):
        if not 1<=limit<=10:raise ValueError('Document limit must be 1–10')
        tokens=re.findall(r'[A-Za-z0-9]{3,}',question)[:20]
        if not tokens:return []
        stop={'the','and','for','what','how','can','are','does','with','that','this','you','when','where'}
        terms=[t for t in tokens if t.lower() not in stop]
        if not terms:return []
        query=' OR '.join('"'+t+'"' for t in terms)
        with self.connect() as db:
            rows=db.execute('''SELECT c.*,bm25(document_search) AS retrieval_score FROM document_search
                JOIN document_chunks c ON c.chunk_id=document_search.chunk_id
                WHERE document_search MATCH ? AND c.city=? ORDER BY retrieval_score,c.chunk_id LIMIT ?''',(query,city,limit)).fetchall()
            return [dict(r) for r in rows]
    def violations(self,city,address,limit=100):
        if not 1<=limit<=1000:raise ValueError('Limit must be 1–1000')
        with self.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM violations WHERE city=? AND upper(address)=upper(?) ORDER BY issued_at DESC LIMIT ?',(city,address.strip(),limit))]
            return {'rows':rows,'complete_building_history':False,'limitation':'Recent issue-date window only; no hit does not establish no violations.'}
    def sample_listings(self):
        from .listings import load_listings
        return load_listings(self.path)
    def transit_stops(self,city,limit=1000):
        if not 1<=limit<=20000:raise ValueError('Stop limit must be 1–20000')
        feed={'New York City':'mta_subway','Philadelphia':'septa:%'}.get(city)
        if feed is None:return []
        with self.connect() as db:
            return [dict(r) for r in db.execute('''SELECT * FROM gtfs_stops WHERE feed_id LIKE ?
                AND (location_type IN ('','0','1')) AND stop_lat IS NOT NULL AND stop_lon IS NOT NULL
                ORDER BY feed_id,stop_id LIMIT ?''',(feed,limit))]
    def historical(self,city,source_id,limit=100):
        if source_id not in ('renthop_train','renthop_test','uci'):raise ValueError('Choose an explicit historical source')
        if not 1<=limit<=1000:raise ValueError('Historical row limit must be 1–1000')
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM historical_listings WHERE city=? AND source_id=? ORDER BY record_id LIMIT ?',(city,source_id,limit))]

    def market_evidence(self, borough, layout='All', period=None, *, as_of=None, locale='zh', max_age_days=90):
        """Current NYC borough evidence; shared Task 2 policy, never historical samples.

        Default period is the newest StreetEasy borough month in the warehouse,
        not a different last-non-null month for each area or metric.
        """
        from .market_rules import assess, normalize_scope, result, supported, validate_request
        validate_request(period, as_of, max_age_days)
        borough, layout = normalize_scope(borough, layout)
        if not supported(borough, layout):
            return result('unsupported_scope', 'unrecognized_area_or_layout', borough, layout,
                          period, locale, max_age_days=max_age_days)
        with self.connect() as db:
            if period is None:
                period = db.execute("""SELECT max(period_start) FROM market_statistics
                    WHERE source_id='streeteasy' AND city='New York City' AND geography_level='borough'
                    AND metric IN ('medianAskingRent','rentalInventory')""").fetchone()[0]
            raw = [dict(r) for r in db.execute("""SELECT * FROM market_statistics
                WHERE source_id='streeteasy' AND city='New York City' AND geography_level='borough'
                AND geography_name=? AND layout=? AND period_start=?
                AND metric IN ('medianAskingRent','rentalInventory') ORDER BY metric""", (borough, layout, period))]
            src = db.execute("SELECT metadata FROM sources WHERE source_id='streeteasy'").fetchone()
        meta = json.loads(src[0]) if src else {}
        files = meta.get('files', [])
        rows = []
        metric_names = {'medianAskingRent': 'median_asking_rent', 'rentalInventory': 'rental_inventory'}
        for row in raw:
            if row['period_end'] != period:
                return result('evidence_gap', 'incompatible_period', borough, layout, period,
                              locale, max_age_days=max_age_days)
            metric = metric_names[row['metric']]
            stem = row['metric'] + '_' + layout
            rows.append({'stat_id': '|'.join(['streeteasy', borough, period, layout, metric]),
                         'source_id': 'streeteasy', 'borough': borough, 'geography_level': 'borough',
                         'period': period, 'layout': layout, 'metric': metric, 'value': row['value'],
                         'currency': 'USD' if metric == 'median_asking_rent' else None,
                         'unit': row['unit'], 'value_status': row['value_status'], 'use_scope': 'current_market',
                         'source_url': meta.get('reference'), 'downloaded_at': meta.get('retrieved_at'),
                         'last_refresh_error': meta.get('last_refresh_error'),
                         'raw_file': files[0].get('path') if files else None,
                         'raw_sha256': files[0].get('sha256') if files else None,
                         'raw_locator': {'zip_member': stem + '.zip', 'csv_member': stem + '.csv',
                                         'column': period, 'areaName': row['geography_name'],
                                         'areaType': row['geography_level'], 'Borough': row['borough']}})
        checked = assess(rows, borough, layout, period, as_of=as_of, locale=locale, max_age_days=max_age_days)
        if checked['status'] == 'available' and (not meta.get('reference') or not files
                                                or not files[0].get('path') or not files[0].get('sha256')):
            return result('evidence_gap', 'missing_source_provenance', borough, layout, period,
                          locale, max_age_days=max_age_days)
        return checked

    @staticmethod
    def canonical_city(city):
        aliases = {'纽约': 'New York City', '纽约市': 'New York City', 'nyc': 'New York City',
                   'new york city': 'New York City', '费城': 'Philadelphia', 'philadelphia': 'Philadelphia'}
        return aliases.get(str(city).strip().casefold(), str(city).strip())

    def knowledge_evidence(self, question, city='New York City', *, retrieval_query=None, limit=3):
        """Bounded local FTS retrieval, with explicit cross-language limitations.

        A small auditable Chinese topic glossary helps known questions. This is
        not a general translator; an upstream model can supply retrieval_query.
        """
        if not 1 <= limit <= 5:
            raise ValueError('Knowledge limit must be 1–5')
        if len(question) > 4000 or (retrieval_query is not None and len(retrieval_query) > 1000):
            raise ValueError('Retrieval input too long')
        city = self.canonical_city(city)
        answer = {'status': 'not_requested', 'reason': 'empty_question', 'city': city,
                  'retrieval_query': '', 'query_strategy': 'none', 'rows': []}
        if city not in ('New York City', 'Philadelphia'):
            return dict(answer, status='unsupported_scope', reason='unsupported_jurisdiction')
        if not question.strip() and not (retrieval_query or '').strip():
            return answer
        query = (retrieval_query or '').strip() if retrieval_query is not None else question.strip()
        strategy = 'explicit' if retrieval_query is not None else 'literal'
        if retrieval_query is None:
            # Limited Chinese topic words mapped to English search terms for the English source documents.
            glossary = {'押金': 'security deposit', '中介费': 'broker fees', '经纪费': 'broker fees',
                        '维修': 'repairs', '修理': 'repairs', '暖气': 'heat heating',
                        '供暖': 'heat heating', '租客权利': 'tenant rights', '租户权利': 'tenant rights',
                        '违章': 'housing violations', '找房': 'apartment hunting',
                        '驱逐': 'eviction', '租约': 'lease'}
            expansions = [value for key, value in glossary.items() if key in question]
            if expansions:
                query = ' '.join(expansions)  # Avoid English filler displacing relevant terms.
                strategy = 'zh_topic_glossary'
        answer.update(retrieval_query=query, query_strategy=strategy)
        # FTS tokenizer is English-oriented. No searchable terms is an explicit gap.
        if not re.search(r'[A-Za-z0-9]{3,}', query):
            return dict(answer, status='retrieval_query_required', reason='provide_source_language_search_terms')
        rows = self.search_documents(query, city, limit=limit)
        for row in rows:
            row['text'] = row['text'][:1400]
            row['source_language'] = 'en'
        return dict(answer, status='available' if rows else 'no_match',
                    reason='local_fts_hits' if rows else 'no_relevant_chunk_found', rows=rows)
