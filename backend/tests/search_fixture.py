def lead(url, **extra):
    # Fixture warehouse: Queens Studio median 2600 USD.
    row = {'url': url, 'title': 'Sunny studio', 'page_type': 'single_listing', 'source_type': 'listing_platform',
           'page_status':'available','availability_evidence':'Available Jan 1','photos':[],'floor_area':None,
           'listed_rent': 2400, 'currency': 'USD', 'bedrooms': 0, 'bathrooms': 1, 'unit_kind': 'whole_unit',
           'neighborhood': 'Astoria', 'address_text': '12-34 31st St', 'availability_claim': 'Available Jan 1',
           'fees_mentioned': None, 'summary': 'Studio.', 'risk_signals': [], 'risk_notes': []}
    row.update(extra)
    return row
