"""Shared OpenAI estimates, in millionths of a dollar. No prompts, addresses or credentials."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import logging
import os
import re
import secrets
import sqlite3
import time

from pydantic import BaseModel, ConfigDict, Field

from ..core.errors import ApiError
from ..llm.client import ModelError
from .pricing import estimate_cost

DAY = 86400
UNIT = 1_000_000


class Limits(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    day: int = Field(20, ge=1, le=1000)
    month: int = Field(80, ge=1, le=10000)
    search: int = Field(20, ge=1, le=1000)
    per_day: int = Field(50, ge=1, le=5000)
    per_minute: int = Field(5, ge=1, le=60)
    paused: bool = False
    revision: int = Field(0, ge=0)


def month_start(now):
    return datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0,
                                                        second=0, microsecond=0).timestamp()


def micros(amount):
    return int((amount * UNIT).to_integral_value(rounding=ROUND_CEILING))


def alias(owner):
    return sha256(owner.encode()).hexdigest()[:16]


class Budget:
    def __init__(self, settings):
        if settings.private_database.resolve() == settings.database.resolve():
            raise ValueError('Usage requires the private database')
        self.settings = settings

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.settings.private_database, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
        finally:
            db.close()

    def initialize(self):
        with self.db(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS ops_policy(id INTEGER PRIMARY KEY, config TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO ops_policy VALUES(1,?)', (Limits().model_dump_json(),))
            db.execute('''CREATE TABLE IF NOT EXISTS ops_charges(
                id TEXT PRIMARY KEY, stamp REAL NOT NULL, account TEXT NOT NULL, kind TEXT NOT NULL,
                reserved INTEGER NOT NULL, spent INTEGER, tokens INTEGER, searches INTEGER)''')
            db.execute('CREATE INDEX IF NOT EXISTS ops_stamp ON ops_charges(stamp)')
            db.execute('CREATE TABLE IF NOT EXISTS ops_turns(id TEXT PRIMARY KEY, stamp REAL, account TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS ops_turn_window ON ops_turns(account,stamp)')

    @staticmethod
    def policy(db):
        return Limits.model_validate_json(db.execute('SELECT config FROM ops_policy WHERE id=1').fetchone()[0])

    def update(self, limits):
        with self.db(True) as db:
            if self.policy(db).revision != limits.revision:
                raise ApiError(409, 'stale_policy', 'Settings changed. Reload before editing.')
            updated = limits.model_copy(update={'revision': limits.revision + 1})
            db.execute('UPDATE ops_policy SET config=? WHERE id=1', (updated.model_dump_json(),))
            return updated

    @staticmethod
    def total(db, start, search=False):
        sql = """SELECT COALESCE(SUM(spent),0),COALESCE(SUM(CASE WHEN spent IS NULL THEN reserved ELSE 0 END),0)
                 FROM ops_charges WHERE stamp>=?"""
        return tuple(db.execute(sql + (" AND kind='search'" if search else ''), (start,)).fetchone())

    def admit(self, session, request_id):
        account = alias(session.owner_id)
        key = sha256(f'{session.project_id}:{request_id}'.encode()).hexdigest()
        with self.db(True) as db:
            now = time.time()
            if db.execute('SELECT 1 FROM ops_turns WHERE id=?', (key,)).fetchone():
                return  # An idempotent replay has no new provider calls.
            limits = self.policy(db)
            if limits.paused:
                raise ApiError(503, 'paid_paused', 'Paid services are temporarily paused.')
            for seconds, cap in ((60, limits.per_minute), (DAY, limits.per_day)):
                count = db.execute('SELECT COUNT(*) FROM ops_turns WHERE account=? AND stamp>?',
                                   (account, now-seconds)).fetchone()[0]
                if count >= cap:
                    raise ApiError(429, 'turn_limit', 'Message limit reached. Please try again later.')
            for start, cap in ((now-DAY, limits.day), (month_start(now), limits.month)):
                if sum(self.total(db, start)) >= cap * UNIT:
                    raise ApiError(429, 'site_budget', 'The site AI budget has been reached.')
            db.execute('INSERT INTO ops_turns VALUES(?,?,?)', (key, now, account))

    def reserve(self, owner, kind, amount):
        ref = secrets.token_hex(16)
        with self.db(True) as db:
            limits = self.policy(db)
            if limits.paused:
                raise ModelError('paid_paused')
            now = time.time()
            windows = [(now-DAY, limits.day, False), (month_start(now), limits.month, False)]
            if kind == 'search':
                windows.append((now-DAY, limits.search, True))
            for start, cap, search in windows:
                if sum(self.total(db, start, search)) + amount > cap * UNIT:
                    raise ModelError('search_budget' if search else 'site_budget')
            db.execute('INSERT INTO ops_charges VALUES(?,?,?,?,?,NULL,NULL,NULL)',
                       (ref, now, alias(owner), kind, amount))
        return ref

    def settle(self, ref, cost, tokens, searches):
        with self.db(True) as db:
            db.execute('UPDATE ops_charges SET spent=?,tokens=?,searches=? WHERE id=? AND spent IS NULL',
                       (cost, tokens, searches, ref))

    def snapshot(self):
        now = time.time()
        start = month_start(now)
        today = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        with self.db() as db:
            limits = self.policy(db)
            def window(since, search=False):
                spent, held = self.total(db, since, search)
                return {'spent': spent/UNIT, 'held': held/UNIT}
            daily = []
            for offset in range(6, -1, -1):
                date = today - timedelta(days=offset)
                rows = db.execute('''SELECT kind, SUM(spent) FROM ops_charges
                    WHERE stamp>=? AND stamp<? GROUP BY kind''', (date.timestamp(), date.timestamp()+DAY))
                daily.append({'date': date.date().isoformat(), **{k:(v or 0)/UNIT for k,v in rows}})
            accounts = [dict(row) for row in db.execute('''
                SELECT account, count(*) calls, coalesce(sum(tokens),0) tokens,
                coalesce(sum(spent),0)/1000000.0 spent,
                (SELECT count(*) FROM ops_turns t WHERE t.account=c.account AND t.stamp>=?) turns
                FROM ops_charges c WHERE stamp>=? GROUP BY account ORDER BY spent DESC LIMIT 50''', (start,start))]
            usage = {}
            for name, table, expr, cap in [
                ('search', 'web_search_usage', 'SUM(COALESCE(actual_calls,reserved_calls))', self.settings.web_search_daily_call_limit),
                ('places', 'google_places_usage', 'COUNT(*)', self.settings.google_places_daily_requests),
                ('travel', 'travel_usage', 'COUNT(*)', self.settings.traveltime_daily_requests)]:
                exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
                count = db.execute(f'SELECT {expr} FROM {table} WHERE stamp>?', (now-DAY,)).fetchone()[0] if exists else 0
                usage[name] = {'used':count or 0, 'limit':cap}
            totals = dict(db.execute('''SELECT COUNT(*) calls, COALESCE(SUM(tokens),0) tokens,
                COUNT(DISTINCT account) accounts FROM ops_charges WHERE stamp>=?''', (start,)).fetchone())
            return dict(limits=limits.model_dump(), day=window(now-DAY), month=window(start),
                        search=window(now-DAY, True), daily=daily, accounts=accounts, usage=usage,
                        totals=totals, model=self.settings.openai_model, timestamp=now)


def metered(settings, schedule, owner, kind, invoke, output_limit, max_searches=0):
    """Reserve before transport, including streaming and parallel area calls.
    Unknown usage (including a killed worker) retains the hold until its window expires.
    """
    if not settings.budget_enabled:
        return invoke()
    if schedule is None or (max_searches and not settings.web_search_price_per_1k_calls):
        raise ModelError('model_pricing_invalid')
    price = Decimal(str(settings.web_search_price_per_1k_calls or 0)) / 1000
    budget = Budget(settings)
    # Same input allowance as the search gate. Cost is an estimate, not an invoice.
    hold = estimate_cost(schedule, 128000, output_limit, 0) + price * max_searches
    ref = budget.reserve(owner, kind, micros(hold))
    try:
        reply = invoke()
    except ModelError as exc:
        if exc.code in ('model_authentication_failed','model_quota_or_rate_limit','model_sdk_missing') or 'http_400' in exc.detail:
            budget.settle(ref, 0, 0, 0)
        raise
    cost = estimate_cost(schedule, reply.input_tokens, reply.output_tokens, reply.cached_input_tokens)
    if cost is not None:
        searches = sum(item.get('type') == 'web_search_call' and (item.get('action') or {}).get('type') == 'search'
                       for item in reply.output) if kind == 'search' else 0
        budget.settle(ref, micros(cost + searches*price), reply.input_tokens + reply.output_tokens, searches)
    if settings.mixed_models and os.getenv('RAILWAY_ENVIRONMENT_ID') and kind in ('chat', 'search'):
        # A provider-reported route, never the requested model as a fallback. No user or task data.
        actual = getattr(reply, 'model', None) or ''
        if not re.fullmatch(r'gpt-(?:6\.2-sol|6\.1-terra|6-luna)(?:-\d{4}-\d\d-\d\d)?', actual):
            actual = 'unknown'
        logging.getLogger('uvicorn.error').info('dwellwise_model kind=%s actual=%s', kind, actual)
    return reply
