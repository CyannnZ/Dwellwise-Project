"""Current deterministic steps. Search and model calls remain unavailable."""
from ...schemas import MarketRequest, ListingRequest, CompareRequest
from ...services import product
from ...core.errors import ApiError


def execute(task, session, settings):
    values = {**task['arguments'],'state_version':task['state_version']}
    if task['kind']=='market_overview':
        values.pop('state_version')
        return product.market_evidence(MarketRequest.model_validate(values),settings)
    if task['kind']=='inventory_query':
        return product.query_inventory(session,ListingRequest.model_validate(values),settings)
    if task['kind']=='comparison':
        return product.compare(session,CompareRequest.model_validate(values))
    raise ApiError(503,'capability_unavailable','The model and live search are not connected yet.')
