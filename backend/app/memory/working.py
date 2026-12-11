"""Project working memory: verified public evidence reused across turns.

This is NOT long-term memory. It is host-written, project-scoped, bounded and
re-validated before every reuse. Entries are dropped when the public warehouse
changes, when they age out, or when the tool kind is not safe to reuse.
See backend/app/memory/README.md for the full layering rules.
"""
from datetime import datetime, timedelta, timezone
import json

# Only read-only public-market evidence is independent of user requirements and
# session-bound references, so only it may be reused without re-querying.
REUSABLE_TOOLS = frozenset({'query_market_comparison', 'get_market_evidence', 'get_market_evidence_batch',
                            'compare_living_options'})
MAX_ENTRIES = 12
MAX_AGE = timedelta(days=30)
MAX_PACKET_CHARS = 24000
MAX_CONTEXT_CHARS = 36000


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'), sort_keys=True)


def signature(tool_name, arguments):
    return tool_name + ':' + dumps(arguments)


def warehouse_key(path):
    """Changes whenever the public warehouse file is rebuilt or replaced."""
    info = path.stat()
    return f'{info.st_size}:{info.st_mtime_ns}'


def _now():
    return datetime.now(timezone.utc)


def valid_entries(ledger, settings, *, now=None):
    """Entries still safe to reuse; anything else is silently discarded."""
    now = now or _now()
    try:
        key = warehouse_key(settings.database)
    except OSError:
        return []
    kept = []
    for entry in ledger or []:
        try:
            stored = datetime.fromisoformat(entry['stored_at'])
        except (KeyError, TypeError, ValueError):
            continue
        if (entry.get('tool_name') in REUSABLE_TOOLS and entry.get('warehouse_key') == key
                and now - stored <= MAX_AGE and isinstance(entry.get('packet'), dict)):
            kept.append(entry)
    return kept[-MAX_ENTRIES:]


def remember(ledger, settings, *, tool_name, arguments, result_ref, packet, task_id, now=None):
    """Append one successful reusable result; newest wins for the same query."""
    if tool_name not in REUSABLE_TOOLS or packet.get('execution_status') != 'success':
        return list(ledger or [])
    if len(dumps(packet)) > MAX_PACKET_CHARS:
        return list(ledger or [])
    sig = signature(tool_name, arguments)
    entries = [entry for entry in valid_entries(ledger, settings, now=now) if entry['signature'] != sig]
    entries.append({'signature': sig, 'tool_name': tool_name, 'arguments': arguments, 'result_ref': result_ref,
                    'packet': packet, 'task_id': task_id, 'warehouse_key': warehouse_key(settings.database),
                    'stored_at': (now or _now()).isoformat()})
    return entries[-MAX_ENTRIES:]


def context_view(entries):
    """What the model sees: newest first, bounded by characters."""
    view, used = [], 0
    for entry in reversed(entries):
        item = {'result_ref': entry['result_ref'], 'tool_name': entry['tool_name'],
                'arguments': entry['arguments'], 'stored_at': entry['stored_at'], 'packet': entry['packet']}
        size = len(dumps(item))
        if used + size > MAX_CONTEXT_CHARS:
            break
        view.append(item)
        used += size
    return view
