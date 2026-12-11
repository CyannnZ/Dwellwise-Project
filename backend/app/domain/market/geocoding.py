"""Conservative matching of numbered US street addresses in geocoding results."""
from dataclasses import dataclass
from math import cos, radians
import re


_ZIP = re.compile(r'(?<![\w-])([0-9]{5})(?:-[0-9]{4})?(?![\w-])')
_NUMBERED_STREET = re.compile(r'^([0-9]{1,6}(?:-[0-9]{1,6})?[a-z]?)\s*,?\s+(.+)$', re.I)
_US_ADDRESS = re.compile(
    r'(?<![\w-])(?P<street>[0-9]{1,6}(?:-[0-9]{1,6})?[a-z]?\s*,? +[a-z0-9][\w .\'-]*?)'
    r'(?: *,[^，。；;\n]{0,100}?| +(?:New York(?: City)?|NYC|Manhattan|Brooklyn|Queens|Bronx|Staten Island)\b[^，。；;\n]{0,55}?)'
    r'(?:\s+|(?<=,))(?:[0-9]{5})(?:-[0-9]{4})?(?![\w-])', re.I,
)
_SUFFIXES = {
    'avenue':'ave', 'street':'st', 'road':'rd', 'boulevard':'blvd', 'place':'pl',
    'drive':'dr', 'lane':'ln', 'court':'ct', 'parkway':'pkwy', 'terrace':'ter', 'square':'sq',
    'circle':'cir', 'highway':'hwy', 'trail':'trl', 'way':'way', 'plaza':'plz',
}
_DIRECTIONS = {'east':'e', 'west':'w', 'north':'n', 'south':'s'}


@dataclass(frozen=True)
class StreetAddress:
    number: str
    street: str
    postcode: str | None


def _street_key(street):
    words = re.findall(r'[a-z0-9]+', street.casefold())
    if words:
        words[0] = _DIRECTIONS.get(words[0], words[0])
        words[-1] = _DIRECTIONS.get(words[-1], _SUFFIXES.get(words[-1], words[-1]))
        if len(words) > 1 and words[-1] in _DIRECTIONS.values():
            words[-2] = _SUFFIXES.get(words[-2], words[-2])
    return ' '.join(words)


def _number_and_street(text):
    match = _NUMBERED_STREET.fullmatch(text.strip())
    return (match[1].casefold(), _street_key(match[2])) if match else ('', '')


def _explicit_street(part):
    number, street = _number_and_street(part)
    words = street.split()
    if words and words[-1] in _DIRECTIONS.values():
        words.pop()
    return bool(number and words and (words[-1] in _SUFFIXES.values() or
                street == 'broadway' or street.startswith('avenue of ')))


def _building_and_street(query):
    parts = [part.strip() for part in re.split('[,，]', query)]
    streets = [i for i, part in enumerate(parts) if _explicit_street(part)]
    if len(streets) == 1 and streets[0] > 0:
        i = streets[0]
        return ', '.join(parts[:i]), ', '.join(parts[i:])
    return None


def street_query(query):
    """When a building precedes one explicit numbered street, geocode the street alone."""
    pair = _building_and_street(query)
    return pair[1] if pair else query.replace('，', ',')


def requested_address(query):
    query = street_query(query)
    match = _US_ADDRESS.search(query)
    if match:
        number, street = _number_and_street(match['street'])
        postal = _ZIP.search(match[0], pos=len(match['street']))
        if number and street and postal:
            return StreetAddress(number, street, postal[1])
    # Also accept a numbered street without a ZIP. Require a street designator
    # so numeric business names do not become strict street-address queries.
    first = query.split(',', 1)[0]
    number, street = _number_and_street(first)
    if _explicit_street(first) and not _ZIP.search(query):
        return StreetAddress(number, street, None)
    return None


def preserve_address_from_source(query, source):
    """Restore an omitted ZIP only when the selected street occurs in the source."""
    # A model may copy just the building or the street from the same address.
    # Bind either to this street and ZIP only when the source pairs them.
    # A tool may select only the employer from "I work at Company, 4 Example Center,
    # 123 Example Ave, New York, NY 10001". Keep the user's own explicit address
    # when it immediately follows that name. Never join separate clauses or locations.
    if not requested_address(query) and len(query) >= 2:
        anchor = re.search(r'(?<![\w-])' + re.escape(query) + r'(?:\s+at\s+|\s*[,，:]\s*)', source, re.I)
        if anchor and source.casefold().count(query.casefold()) == 1:
            rest = source[anchor.end():].replace('，', ',')
            building = re.match(r"\d+[a-z]? +[\w .'-]{1,54} (?:center|centre|tower|building|plaza) *, *", rest, re.I)
            street = rest[building.end():] if building else rest
            address = _US_ADDRESS.match(street)
            if (address and _explicit_street(address['street']) and not _US_ADDRESS.search(street[address.end():])
                    and not re.search(r'\b(?:or|and|but|near|from|instead|not)\b', address[0], re.I)
                    and not re.search(r'[,;]\s*\d+\s+\w+', address[0])):
                name = re.fullmatch(r"\d+[a-z]? +[\w .'-]{1,54} (?:center|centre|tower|building|plaza)", query, re.I)
                prefix = building[0] if building else (query + ', ' if name else '')
                return prefix + address[0]
            if address:
                # Don't let the older prefix fallback silently pick the first of two addresses.
                return query
    pair = _building_and_street(source)
    if pair:
        prefix, suffix = pair
        match = _US_ADDRESS.match(suffix)
        street = match['street'] if match else suffix.split(',', 1)[0]
        if query.casefold() in (prefix.casefold(), street.casefold(), suffix.casefold()):
            return f'{prefix}, {match[0] if match else suffix}'
    selected = requested_address(query)
    if selected and selected.postcode:
        return query
    matches = {match[0] for match in _US_ADDRESS.finditer(source)
               if query.casefold() == match['street'].casefold() or match[0].startswith(query)}
    return next(iter(matches)) if len(matches) == 1 else query


def candidate_address(properties, label):
    # Some records put the street number and street into separate label components.
    parts = [part.strip() for part in label.split(',')]
    start = parts[0] if parts else ''
    tail = parts[1:]
    if re.fullmatch(r'[0-9]+(?:-[0-9]+)?[a-z]?', start, re.I) and tail:
        start = f'{start} {tail.pop(0)}'
    number, street = _number_and_street(start)
    number = str(properties.get('house_number') or number).strip().casefold()
    if properties.get('street'):
        street = _street_key(str(properties['street']))
    postal_text = str(properties.get('postcode') or ', '.join(tail))
    postal = _ZIP.search(postal_text)
    return StreetAddress(number, street, postal[1] if postal else None) if number and street else None


def matches_address(expected, actual):
    return bool(actual and actual.number == expected.number and actual.street == expected.street
                and (expected.postcode is None or actual.postcode == expected.postcode))


def addressed_poi(properties):
    # A named business/institution can locate its street address. A point for a
    # road, boundary, neighbourhood or postcode does not identify a building.
    return (properties.get('category') in {'amenity', 'office', 'shop', 'craft', 'healthcare', 'tourism', 'leisure'}
            and bool(properties.get('house_number') and properties.get('street')))


def address_label(properties):
    street = f"{properties['house_number']} {properties['street']}"
    return ', '.join(dict.fromkeys(str(part) for part in
        (street, properties.get('district'), properties.get('city'), properties.get('postcode')) if part))


def nearby(a, b):
    """Approximate distance for grouping duplicate records within 50 metres."""
    latitude_metres = (a.latitude - b.latitude) * 111_320
    longitude_metres = (a.longitude - b.longitude) * 111_320 * cos(radians((a.latitude+b.latitude)/2))
    return latitude_metres**2 + longitude_metres**2 <= 50**2
