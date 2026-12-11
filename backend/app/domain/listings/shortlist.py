"""Host-built side-by-side of the viable web leads, from page-stated facts only.

Built as soon as two or more listings are verified or potential matches, so the advisor can
offer a comparison without another tool call. It compares what the pages state against the
user's own requirements (rent, commute, workspace, natural light, availability); anything a
page does not state stays unknown. Rows keep the delivered order (stated priorities, then the
public default order v1); this is not a fit score and it never ranks by itself.
"""
import re
from backend.app.domain.recommendations.engine import active

VIABLE = ('verified_match', 'potential_match')
MAX_ROWS = 5
# Words in the user's own custom conditions that make a dimension one they asked about.
WORKSPACE_WORDS = re.compile(r'work\s*space|desk|office|study|den|work from home|wfh|书桌|办公|工作|学习', re.I)
LIGHT_WORDS = re.compile(r'light|sun|bright|window|exposure|采光|阳光|光线|朝南|明亮', re.I)
COMMUTE_FIELDS = ('commute_cap', 'ideal_commute', 'commute_transit', 'commute_walk', 'commute_drive', 'commute_bicycle')


def asked_about(document):
    """Which comparison dimensions the user's requirements mention (custom labels/descriptions)."""
    text = []
    for name, slot in document.requirements:
        if name.startswith('custom:') and active(slot) and slot.value is not None:
            value = slot.value.model_dump() if hasattr(slot.value, 'model_dump') else slot.value
            if isinstance(value, dict):
                text.append(f"{value.get('label', '')} {value.get('description', '')}")
    joined = ' '.join(text)
    requirements = document.requirements
    return {'rent': active(requirements.budget_cap) or active(requirements.ideal_budget),
            'commute': active(requirements.destination) or any(active(getattr(requirements, field)) for field in COMMUTE_FIELDS),
            'workspace': bool(WORKSPACE_WORDS.search(joined)),
            'natural_light': bool(LIGHT_WORDS.search(joined)),
            'availability': active(requirements.move_in)}


def rent_cell(lead, document):
    rent, net = lead.get('listed_rent'), lead.get('net_effective_rent')
    cell = {'amount': rent if rent is not None else net,
            'basis': 'listed' if rent is not None else 'net_effective' if net is not None else 'unknown',
            'vs_limit': None}
    cap = document.requirements.budget_cap
    if active(cap) and cap.value.currency == 'USD' and cap.value.basis == 'monthly_rent':
        if rent is not None:
            gap = rent - cap.value.amount
            cell['vs_limit'] = {'limit': cap.value.amount, 'kind': cap.kind,
                                'state': 'within' if gap <= 0 else 'over', 'difference': abs(gap)}
        else:
            cell['vs_limit'] = {'limit': cap.value.amount, 'kind': cap.kind, 'state': 'unknown', 'difference': None}
    return cell


def commute_cell(lead):
    """TravelTime minutes per mode when computed this turn (lead_commute); otherwise the reason."""
    area = lead.get('search_area') or lead.get('neighborhood')
    commute = lead.get('commute') or {}
    if commute.get('status') != 'ok':
        return {'status': 'not_computed', 'area': area, 'reason': commute.get('status') or 'no_verified_location'}
    return {'status': 'computed', 'area': area,
            'minutes': {row['mode']: row['minutes'] for row in commute.get('modes', []) if row.get('status') == 'ok'},
            'straight_line_km': commute.get('straight_line_km'), 'scenario': commute['scenario']['label'],
            'source': commute.get('source')}


def stated(note, fallback=None):
    if note:
        return {'stated': note, 'seen_by': 'search'}
    return {'stated': fallback, 'seen_by': 'page'} if fallback else {'stated': None, 'seen_by': None}


def availability_cell(lead):
    when = lead.get('available_on') or {}
    return {'basis': lead.get('availability_basis'),
            'from': 'now' if when.get('immediate') else when.get('date'),
            'seen_by': when.get('seen_by'),
            'move_in_to_confirm': 'move_in' in ((lead.get('fit') or {}).get('ask_publisher') or [])}


def build_shortlist(leads, document):
    """None until at least two viable leads exist; otherwise up to five rows in delivered order."""
    viable = [lead for lead in leads if (lead.get('fit') or {}).get('match_level') in VIABLE]
    if len(viable) < 2:
        return None
    rows = []
    for lead in viable[:MAX_ROWS]:
        workspace_fallback = lead.get('floor_area')
        rows.append({'lead_ref': lead['lead_ref'], 'title': lead.get('title'), 'match_level': lead['fit']['match_level'],
                     'unverified_must_haves': lead['fit'].get('unverified_must_haves', []),
                     'area': lead.get('search_area'),
                     'layout': {'bedrooms': lead.get('bedrooms'), 'bathrooms': lead.get('bathrooms'), 'unit_kind': lead.get('unit_kind')},
                     'rent': rent_cell(lead, document), 'commute': commute_cell(lead),
                     'workspace': stated(lead.get('workspace_note'), workspace_fallback),
                     'natural_light': stated(lead.get('light_note')),
                     'availability': availability_cell(lead),
                     'soft_missed': lead['fit'].get('soft_missed', [])})
    return {'dimensions': ['rent', 'commute', 'workspace', 'natural_light', 'availability'],
            'asked_about': asked_about(document), 'rows': rows,
            'order_basis': 'delivered order: stated priorities, then public default order v1; not a suitability score',
            'note': 'Page-stated facts only. Unknown stays unknown; commute minutes are TravelTime estimates for a fixed scenario, computed only for listings with a located street address.'}
