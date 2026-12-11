"""Read-only, factual presentation helpers; no prediction explanations invented."""
from pathlib import Path
from urllib.parse import urlencode
import math
from backend.app.domain.recommendations.engine import LABELS, base_key

ROOT=Path(__file__).resolve().parents[4]
LAYOUTS={'studio':'Studio','one_bedroom':'1 bedroom','two_bedroom':'2 bedrooms','three_plus':'3+ bedrooms'}
FACILITIES={'laundry_in_unit':'in-unit laundry','laundry_available':'laundry','elevator':'elevator','cats_allowed':'cats allowed','dogs_allowed':'dogs allowed','parking':'parking','air_conditioning':'air conditioning','accessible':'accessibility features'}
MODES={'transit':'transit','walk':'walking','bicycle':'cycling','drive':'driving','compare':'not decided yet'}


def local_photos(row):
    photos=[]
    for name in row.get('local_photos',[]):
        p=(ROOT/name).resolve()
        if p.is_relative_to(ROOT.resolve()) and p.is_file():photos.append(str(p))
    return photos


def position_known(row):
    return all(isinstance(row.get(k),(int,float)) and math.isfinite(row[k]) for k in ['latitude','longitude']) and 40.45<=row['latitude']<=41.05 and -74.3<=row['longitude']<=-73.65


def map_link(row):
    query=f"{row['latitude']},{row['longitude']}" if position_known(row) else f"{row.get('address','')}, New York City, NY, USA"
    return 'https://www.google.com/maps/search/?'+urlencode({'api':1,'query':query})


def route_link(row,doc):
    d=doc.requirements.destination;m=doc.requirements.commute_mode
    if d.status!='active' or not d.confirmed:return None
    # Only a user-initiated external link. No server-side address upload or API call.
    origin=f"{row['latitude']},{row['longitude']}" if position_known(row) else f"{row.get('address','')}, New York City, NY, USA"
    params={'api':1,'origin':origin,'destination':d.value.address}
    modes={'walk':'walking','bicycle':'bicycling','drive':'driving','transit':'transit'}
    # Several accepted modes: the map link opens with the first one; the user can switch there.
    first=(m.value[0] if isinstance(m.value,list) else m.value) if m.status=='active' else None
    if first in modes:params['travelmode']=modes[first]
    return 'https://www.google.com/maps/dir/?'+urlencode(params)


def facility_text(row,field):
    v=row.get(field)
    return 'Listing says yes / allowed' if v is True else 'Listing says no / not allowed' if v is False else 'Not stated in the listing'


def difference(a,b):
    """Differences are facts, not asserted reasons for a model's score."""
    pieces=[]
    if a.get('rent') is None or b.get('rent') is None:
        pieces.append('At least one page does not state the monthly rent, so prices cannot be compared')
    else:
        price=a['rent']-b['rent']
        pieces.append(f"${abs(price):,.0f} per month {'more' if price>0 else 'less'} than the other" if price else 'Same advertised monthly rent')
    if position_known(a) and position_known(b):
        lat1,lat2=math.radians(a['latitude']),math.radians(b['latitude'])
        dlat=lat2-lat1;dlon=math.radians(b['longitude']-a['longitude'])
        h=math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
        km=6371*2*math.asin(min(1,math.sqrt(h)))
        pieces.append(f'The two listing points are about {km:.1f} km apart (straight line, not commute distance)')
    for key,label in [('bedrooms','bedroom'),('bathrooms','bathroom')]:
        av,bv=a.get(key),b.get(key)
        if isinstance(av,(int,float)) and isinstance(bv,(int,float)) and av!=bv:
            pieces.append(f"{abs(av-bv):g} {'more' if av>bv else 'fewer'} {label}(s)")
    for key,label in [('laundry_in_unit','in-unit laundry'),('elevator','an elevator'),('cats_allowed','cats allowed')]:
        if a.get(key) is True and b.get(key) is not True:
            pieces.append(f'This listing mentions {label}; the other '+('does not say' if b.get(key) is None else 'explicitly does not'))
        elif b.get(key) is True and a.get(key) is not True:
            pieces.append(f'The other listing mentions {label}; this one '+('does not say' if a.get(key) is None else 'explicitly does not'))
    if len(pieces)==1:pieces.append('The other shown attributes are similar; compare location using the photos and map')
    return pieces[:5]


def ranking_explanation(rid, result, by_id):
    soft = result['soft_checks'].get(rid, {})
    met = [LABELS.get(k, k) for k, v in soft.items() if v['state'] == 'satisfied']
    missed = [LABELS.get(k, k) for k, v in soft.items() if v['state'] == 'failed']
    unknown = [LABELS.get(k, k) for k, v in soft.items() if v['state'] == 'unknown']
    supported = any(item['before'] == rid or item['after'] == rid for item in result['precedence'])
    reason = ('The order comes from the soft goals and priorities you stated explicitly.' if supported else
              'Your current conditions cannot tell which of these fits better; shown in stable ID order.')
    return {'reason': reason, 'met': met, 'missed': missed, 'unknown': unknown,
            'caveat': 'Display order does not reflect personal preference, housing quality or current availability.'}


def readable_requirements(doc):
    values=[]
    for name,s in doc.requirements:
        if s.status!='active':continue
        v=s.value
        if name in ['ideal_budget','budget_cap']:
            label='Monthly rent' if v.basis=='monthly_rent' else 'Full monthly cost'
            text=f"{label} {'at most' if name=='budget_cap' else 'ideally no more than'} {v.currency} {v.amount:,.0f}"
        elif name in ['ideal_commute','commute_cap']:text=f"Commute {'at most' if name=='commute_cap' else 'ideally no more than'} {v:g} min"
        elif name=='destination':text='School / workplace: '+v.address
        elif name=='commute_mode':text='Travel mode: '+(' or '.join(MODES[x] for x in v) if isinstance(v,list) else MODES[v])
        elif name=='layout':text='Layout: '+('accepts '+ ', '.join(LAYOUTS[x] for x in v.accepted) if v.accepted else '')+('; does not accept '+', '.join(LAYOUTS[x] for x in v.excluded) if v.excluded else '')
        elif name in FACILITIES:text=('Must ' if s.kind=='hard' else 'Prefer ')+('have / allow ' if v else 'not have / not allow ')+FACILITIES[name]
        elif name=='priorities':text='; '.join(f'{LABELS.get(p.higher,p.higher)} before {LABELS.get(p.lower,p.lower)}' for p in v)
        elif name=='concessions':text='; '.join(f'With {FACILITIES[c.if_field]}, {LABELS[c.relax_field]} may increase by {c.extra:g} '+(c.currency or 'min') for c in v)
        elif name=='move_in':text=f'Move-in: {v.describe()}'
        elif name=='rental_scope':text='Rental type: '+{'whole_unit':'whole unit','shared':'shared / room','either':'either'}[v]
        elif name=='private_bathroom':text='Private bathroom: '+('required' if v else 'not required')
        elif name=='max_bedrooms':text=f'At most {v} bedroom(s)'
        elif name=='max_bathrooms':text=f'At most {v:g} bathroom(s)'
        elif name=='shared_occupancy_limit':text=f"Shared with at most {v.max_people} people ({'including you' if v.count_basis=='total_occupants' else 'not including you'})"
        elif name=='occupants':text=f'Occupants: {v}'
        elif name=='lease_months':text=f'Lease: {v} months'
        elif name=='pets':text='Pets: '+('yes' if v else 'no')
        elif name=='preferred_areas':text='Areas to look at: '+', '.join(v)
        elif name=='rent_split':text='Rent split: '+{'equal':'equal','by_room_size':'by room size','by_income':'by income','fixed_shares':'fixed shares','other':'other'}[v.method]+(f' ({v.note})' if v.note else '')
        elif name in ('commute_transit','commute_walk','commute_drive','commute_bicycle'):text=f"{name.removeprefix('commute_')}:{'<' if v.comparison=='lt' else '≤'}{v.minutes:g}min"
        elif name.startswith('custom:'):text=f'{v.label}: {v.description}'
        else:continue
        values.append(text)
    return values
