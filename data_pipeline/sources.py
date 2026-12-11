"""Official public sources. No paid endpoints or API credentials are used."""
from datetime import date, timedelta
from urllib.parse import urlencode

ACS = 'https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/'


def specifications(as_of=None):
    day = date.fromisoformat(as_of) if as_of else date.today()
    start = (day - timedelta(days=29)).isoformat()
    end = (day + timedelta(days=1)).isoformat()
    def item(id, url, kind, city, scope, reference, **kwargs):
        return dict(id=id, url=url, kind=kind, city=city, scope=scope,
                    reference=reference, attribution=id, **kwargs)
    result = [
        item('streeteasy', 'https://cdn-charts.streeteasy.com/Master%20Report.zip', 'streeteasy', 'New York City',
             'All published NYC rental areas and five layout categories; monthly observations, not available units',
             'https://streeteasy.com/blog/data-dashboard/'),
        item('zori', 'https://files.zillowstatic.com/research/public_csvs/zori/Metro_zori_uc_sfrcondomfr_sm_month.csv',
             'zori', 'NYC and Philadelphia metros', 'New York and Philadelphia metropolitan areas; all homes; smoothed ZORI',
             'https://www.zillow.com/research/data/'),
        item('acs_geography', ACS+'documentation/Geos20245YR.txt', 'acs_geo', 'NYC and Philadelphia',
             '2020–2024 ACS five-year geography metadata; selected counties, places and tracts',
             'https://www.census.gov/programs-surveys/acs/data/summary-file.html'),
        item('acs_rent', ACS+'data/5YRData/acsdt5y2024-b25064.dat', 'acs', 'NYC and Philadelphia',
             '2020–2024 five-year median gross rent and margin of error; occupied cash-rent housing, not asking rent',
             'https://www.census.gov/programs-surveys/acs/data/summary-file.html', table='B25064'),
        item('acs_rent_by_bedrooms', ACS+'data/5YRData/acsdt5y2024-b25031.dat', 'acs', 'NYC and Philadelphia',
             '2020–2024 five-year median gross rent by bedroom count and margin of error; '
             'occupied cash-rent housing, with no bathroom breakdown',
             'https://api.census.gov/data/2024/acs/acs5/groups/B25031.html', table='B25031'),
        item('acs_income', ACS+'data/5YRData/acsdt5y2024-b19013.dat', 'acs', 'NYC and Philadelphia',
             '2020–2024 five-year median household income and margin of error; regional context only',
             'https://www.census.gov/programs-surveys/acs/data/summary-file.html', table='B19013'),
        item('mta_subway', 'https://rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip', 'gtfs', 'New York City',
             'Regular subway GTFS; scheduled service only, not all transit modes or live disruptions',
             'https://www.mta.info/developers'),
        item('septa', 'https://www3.septa.org/developer/gtfs_public.zip', 'gtfs', 'Philadelphia',
             'SEPTA supplied bus and rail schedules, including nested archives; not live arrivals',
             'https://www3.septa.org/developer/'),
        item('hpd_recent', 'https://data.cityofnewyork.us/resource/wvxf-dwi5.json', 'hpd', 'New York City',
             f'Violations issued {start} <= date < {end}; at most 100000, all statuses; NOT full building history',
             'https://www.nyc.gov/site/hpd/about/open-data.page', start=start, end=end, max_pages=10, page_size=10000),
        item('philly_li_recent', 'https://phl.carto.com/api/v2/sql', 'li', 'Philadelphia',
             f'Violations issued {start} <= date < {end}; at most 50000, all statuses; NOT full building history',
             'https://data.phila.gov/visualizations/li-violations', start=start, end=end, max_pages=5, page_size=10000),
    ]
    for id, city, title, url in [
        ('nyc_hunting', 'New York City', 'Apartment Hunting Tips', 'https://www.nyc.gov/site/hpd/services-and-information/apartment-hunting-tips.page'),
        ('nyc_tenant', 'New York City', 'Tenant Rights and Responsibilities', 'https://www.nyc.gov/site/hpd/services-and-information/tenants-rights-and-responsibilities.page'),
        ('nyc_broker_fees', 'New York City', 'FARE Act: Broker Fees FAQ', 'https://www.nyc.gov/site/dca/about/FAQ-Broker-Fees.page'),
        ('nyc_violations_help', 'New York City', 'How to check and clear HPD violations', 'https://www.nyc.gov/site/hpd/services-and-information/clear-violations.page'),
        ('philly_suitability', 'Philadelphia', 'Rental suitability', 'https://www.phila.gov/departments/fair-housing-commission/tenant-protections/rental-suitability/'),
    ]:
        result.append(item(id, url, 'document', city, 'Official page snapshot for retrieval; recheck current rules at source', url, title=title))
    return result


def page_url(spec, offset):
    size = spec['page_size']
    if spec['kind'] == 'hpd':
        fields = 'violationid,buildingid,boro,housenumber,streetname,zip,apartment,class,novissueddate,currentstatus,currentstatusdate,violationstatus,novdescription'
        return spec['url']+'?'+urlencode({'$select':fields, '$where':f"novissueddate >= '{spec['start']}T00:00:00' AND novissueddate < '{spec['end']}T00:00:00'",
            '$order':'violationid ASC', '$limit':size, '$offset':offset})
    fields = 'objectid,violationnumber,address,unit_num,zip,violationdate,violationstatus,violationresolutiondate,violationcodetitle'
    sql = f"SELECT {fields} FROM violations WHERE violationdate >= '{spec['start']}' AND violationdate < '{spec['end']}' ORDER BY objectid ASC LIMIT {size} OFFSET {offset}"
    return spec['url']+'?'+urlencode({'q':sql})
