"""Comparable descriptive price strata, independent of the user interface."""
import math
from .query import summarize_rents


def bedroom_label(value):
    return 'Layout not stated' if value is None else 'Studio' if value == 0 else f'{value} bedroom(s)'


def range_prices(result):
    """Keep P2's comparable strata; never blend layouts into an area-wide price."""
    width = result['config'].distance_band_km
    bins = {}
    for row in result['rows']:
        band = math.floor(result['distances_km'][row.record_id] / width)
        bins.setdefault(band, []).append(row)
    output = []
    for band, rows in sorted(bins.items()):
        for group in summarize_rents(rows, minimum=result['config'].min_sample_size)['groups']:
            output.append({'Range (straight line)':f"{band*width:g}–{min((band+1)*width,result['query'].radius_km):g} km",
                'Layout':bedroom_label(group['bedrooms']), 'Currency':group['currency'],
                'Median asking rent':group['median'], 'Typical range (P25–P75)':f"{group['p25']:,.0f}–{group['p75']:,.0f}",
                'Sample size':group['n'], 'Note':'Small sample, reference only' if group['small_sample'] else 'Sample reference only',
                'Record level':group['granularity'], 'Type':group['property_type'],
                'Rental scope':group['rental_scope'], 'Price basis':group['rent_basis'], 'Year':group['vintage']})
    return output
