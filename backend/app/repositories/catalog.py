"""Historical display facts and photo matching; no model inference or training."""
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / 'data/seeds/historical_display.json'


def tags(values):
    synonyms = {'prewar':'pre-war', 'roofdeck':'roof deck', 'roof-deck':'roof deck',
                'in-unit washer/dryer':'laundry in unit', 'washer/dryer in unit':'laundry in unit',
                'washer/dryer in building':'laundry in building'}
    if not isinstance(values, list):
        return []
    return sorted({synonyms.get(' '.join(str(x).casefold().split()), ' '.join(str(x).casefold().split()))
                   for x in values if str(x).strip()})


def facts(raw):
    ts=set(tags(raw['features']));bed=raw.get('bedrooms')
    layout='studio' if bed==0 else 'one_bedroom' if bed==1 else 'two_bedroom' if bed==2 else 'three_plus' if isinstance(bed,(int,float)) and bed>=3 else None
    positive={'laundry_in_unit':{'laundry in unit','in-unit laundry'},'laundry_available':{'laundry in unit','in-unit laundry','laundry in building','laundry room','laundry'},
              'cats_allowed':{'cats allowed'},'dogs_allowed':{'dogs allowed'},'elevator':{'elevator'},
              'parking':{'parking','parking space','garage','on-site parking'},'air_conditioning':{'air conditioning'},'accessible':{'wheelchair access','wheelchair accessible'}}
    row={'listing_id':str(raw['listing_id']),'market_ref':'nyc','scenario_ref':'renthop-2016','historical':True,
         'current_available':None,'availability_verified_at':None,'rent':raw['price'],'currency':'USD','monthly_total':None,'monthly_total_complete':False,
         'layout':layout,'bedrooms':bed,'bathrooms':raw.get('bathrooms'),'address':raw.get('street_address') or raw.get('display_address'),
         'latitude':raw.get('latitude'),'longitude':raw.get('longitude'),'city':'New York City','country':'United States',
         'photo_urls':raw.get('photos',[]),'local_photos':[],
         'created':raw.get('created'),'feature_mentions':sorted(ts),'fact_source':'RentHop historical advertisement; not independently verified',
         'rental_scope':None,'max_occupants':None,'move_in_range':None,'lease_months_offered':None,'route':None,'area_sqft':None}
    for field,words in positive.items():row[field]=True if ts&words else None
    if ts&{'no pets','pets not allowed'}:
        for field in ['cats_allowed','dogs_allowed']:
            row[field]=None if row[field] is True else False
    return row


def matched_local_photos(raw,index):
    """Only original URL basenames + same listing ID; never borrow a building's photos."""
    names={Path(urlparse(u).path).name for u in raw.get('photos',[]) if isinstance(u,str)}
    found=[]
    for relative in index.get(str(raw['listing_id']),[]):
        path=(ROOT/relative).resolve()
        if path.is_relative_to(ROOT.resolve()) and path.is_file() and path.name in names:
            found.append(str(path.relative_to(ROOT)).replace('\\','/'))
    return found
