"""Recognize unambiguous requests for immediate listings. Other turns stay with the advisor."""
import re


# A project may be ready while this particular turn is about a decision.
# Do not use this classifier to authorize a search or to change any preference.
_PAUSE = re.compile(
    r"\b(?:do not|don['’]t|no need to|hold off on|before you|without)\s+(?:start\s+)?(?:search|look for|find|show me|pull up)"
    r"|\b(?:no (?:new |more )?(?:search|listings)|not ready to (?:look|search)|just (?:exploring|browsing))\b"
    r"|^\s*not yet(?:[,.!?]|$)"
    r"|(?:先不|别|不用|不要|暂不|暂时不|不需要)(?:再|急着|帮我|给我|开始)*(?:搜|找|查房|看房|推荐房)|只想先了解", re.I)
_REQUEST = re.compile(
    r"\b(?:start (?:the |a )?search(?:ing)?\b|search (?:now|for|again|in)\b|(?:show|find|pull up|look for|search for|send)\b"
    r"[^.!?;\n]{0,65}\b(?:apartments?|rentals?|homes?|places?|studios?|units?|listings?|one[- ]bedrooms?|options?)\b)"
    r"|开始找房|(?:搜|找|推荐|看看|看一下|给我).{0,14}(?:房源|公寓|套房|租房)|帮我找房", re.I)
_DECISION = re.compile(
    r"\b(?:how (?:should|would|do) (?:i|you|we) (?:think|choose|decide|weigh)|worth (?:it|the|paying|spending)"
    r"|which (?:one|two|of|would|should)|what (?:can i afford|would you do)|torn between|trade[- ]?offs?"
    r"|compare (?:these|those|the (?:two|three|four)|both|them)|narrow (?:it|these|my list) down"
    r"|pros and cons|is (?:that|this|my budget|it) (?:realistic|feasible|possible)|i['’]m still (?:stuck|unsure))\b"
    r"|怎么选|如何选|怎么取舍|怎么判断|纠结|划算|值不值|值得|可行吗|现实吗|合理吗|哪[一两几]?套|比较一下|对比这|要不要加|还能租吗", re.I)


def decision_only(text):
    return bool(_PAUSE.search(text) or (_DECISION.search(text) and not _REQUEST.search(text)))


def pending_search_request(messages):
    """Carry a concrete request over a single host confirmation, never over unrelated replies."""
    for message in reversed(messages):
        if message.get('role') != 'user' or message.get('request_id', '').startswith('advisor-place:'):
            continue
        text = message.get('text', '')
        return bool(_REQUEST.search(text) and not _PAUSE.search(text))
    return False


_ASK = re.compile(
    r'(?:(?:please\s+)?(?:show me|find(?: me)?|search for)\s+(?:current\s+|available\s+)?'
    r'(?:listings|apartments|rentals)(?:\s+in\s+@area)?(?:\s+within (?:that|my) budget)?'
    r'(?:\s+(?:and|with) (?:their )?source links)?(?:\s+now)?'
    r'|(?:请|现在|那就|直接|帮我|给我)*(?:开始找房|找房|搜房|搜索房源|查找房源|找房源|看房源))', re.I)
_HOLD = re.compile(r"""\b(?:if|unless|later|wait|before|example|instead|except|exclude|without searching|don't|do not|not yet)\b|如果|等到|别搜|不要搜|先不|暂不|举例|例如|排除|[“”"‘’「」？?]""", re.I)


def requested_area(text, catalog, saved_areas, *, after_save):
    """Only fast-track a direct command and one clearly referenced rental area."""
    # An exclusion of utilities from the rent is not a request to wait.
    intent_text = re.sub(r'\bbefore utilities\b|\bnot (?:the )?(?:discounted )?net rent\b', '', text, flags=re.I)
    if _HOLD.search(intent_text) or re.search(r"\b(?:not|never|avoid|maybe|suppose|imagine|hypothetical|when|after|once)\b|暂时|假如|别找|不要找|不想", intent_text, re.I):
        return None
    clauses = [c.strip() for c in re.split(r'[.!。！;；\n]+', text) if c.strip()]
    if not clauses or (len(clauses) != 1 and not after_save):
        return None
    mentioned = [a for a in set(catalog) if re.search(r'(?<![\w-])' + re.escape(a) + r'(?![\w-])', text, re.I)]
    if len(mentioned) > 1:
        return None
    command = clauses[-1]
    if mentioned:
        area = mentioned[0]
        if saved_areas and area.casefold() not in {a.casefold() for a in saved_areas}:
            return None
        # A workplace or an area to avoid is not the requested search area.
        if not re.search(r'\b(?:apartment|studio|room|listings|apartments|rentals|live|living)\s+in\s+'
                         + re.escape(area) + r'(?![\w-])', text, re.I):
            return None
        command = re.sub(re.escape(area), '@area', command, flags=re.I)
    elif len(saved_areas) == 1 and saved_areas[0] in catalog:
        area = saved_areas[0]
    else:
        return None
    return area if _ASK.fullmatch(command) else None
