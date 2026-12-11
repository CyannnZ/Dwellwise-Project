"""Rules for what may enter long-term memory, shared by every write path.

Auto-save (source='user_statement') follows these rules; README.md explains them:
1. Only the user's own words in the current message, bound to a source_ref the host
   checks. Never behaviour (clicks, photos, dwell time), tool results, listing facts or
   model guesses.
2. Only stable facts about how to talk to the user or their life: language,
   communication_preference, stable_preference, decision (a reason they gave).
   Summaries are saved only when the user asks.
3. Always project scope. Cross-project needs the user's explicit choice.
4. Never sensitive data (filter below), never a requirement change: memory is context,
   requirements still go through proposal and confirmation.
5. Bounded: at most 3 per turn, 30 auto entries per project, no near-duplicates.
   The user sees every save with an undo, and can edit or delete it later.
"""
import re

AUTO_CATEGORIES = ('language', 'communication_preference', 'stable_preference', 'decision')
MAX_AUTO_PER_TURN = 3
MAX_AUTO_PER_PROJECT = 30
MAX_AUTO_CHARS = 300

SENSITIVE = [
    ('email', re.compile(r'[^\s@]+@[^\s@]+\.[a-z]{2,}', re.I)),
    # North American and Chinese mobile formats; dates and prices do not match.
    ('phone', re.compile(r'(?<![\d-])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?![\d-])|(?<!\d)1[3-9]\d{9}(?!\d)')),
    ('government_id', re.compile(r'\b\d{3}-\d{2}-\d{4}\b|身份证|护照号|passport\s*(?:no|number|#)|\bssn\b', re.I)),
    ('payment_card', re.compile(r'(?<!\d)(?:\d[ -]?){13,19}(?!\d)')),
    ('account', re.compile(r'银行卡|账号|account\s*(?:no|number|#)|routing\s*number|password|密码', re.I)),
    ('income', re.compile(r'(?:年薪|月薪|收入|工资|salary|income)\s*(?:是|为|is|:|：)?\s*\$?\d', re.I)),
    ('street_address', re.compile(
        r'\b\d{1,5}(?:-\d{1,5})?\s+(?:[A-Za-z0-9.]+\s+){0,3}(?:st|street|ave|avenue|rd|road|blvd|boulevard|ln|lane|dr|drive)\b'
        # Chinese patterns are intentional (multilingual input). "7号线" (Line 7) and "7路公交" (Bus 7) are transit lines, not addresses.
        r'|\d+\s*(?:号楼|号院|弄|室)|(?:路|街|大道)\s*\d+\s*号', re.I)),
]

LANGUAGE = re.compile(r'英文|中文|英语|汉语|语言|english|chinese|mandarin|spanish|language|用.{0,4}(?:语|文)回答', re.I)
STYLE = re.compile(r'简短|简洁|详细|先给结论|少点|别太长|直接说|bullet|brief|short|concise|detailed|straight to the point|tl;?dr', re.I)
DECISION = re.compile(r'因为|所以|放弃|不考虑|排除|决定|because|ruled? out|decided|not considering|drop(?:ped)?\b', re.I)


def sensitive(content):
    """Name of the first sensitive pattern found, else None."""
    for name, pattern in SENSITIVE:
        if pattern.search(content or ''):
            return name
    return None


def classify(content, scope):
    if LANGUAGE.search(content):
        return 'language'
    if STYLE.search(content):
        return 'communication_preference'
    if scope == 'project' and DECISION.search(content):
        return 'decision'
    return 'stable_preference'


def normalized(text):
    return re.sub(r'[\W_]+', '', (text or '').casefold())


def duplicate(content, existing):
    key = normalized(content)
    for row in existing:
        other = normalized(row['content'])
        if key and other and (key == other or key in other or other in key):
            return row
    return None
