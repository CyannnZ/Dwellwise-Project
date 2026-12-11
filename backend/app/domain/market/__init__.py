"""P2 public tools. No model imports, automatic downloads or Agent strategy."""
from .contracts import EngineeringConfig, Inventory, Listing, Point, Query, TimeScenario
from .inventory import load_local, load_authorized_snapshot
from .query import query_listings, summarize_rents, fee_facts
from .commute import CommuteTools, permitted_modes
from .overview import build_overview
from .providers import GoogleMaps, availability


def tool_schemas():
    """Each returned value is an independent JSON Schema document."""
    from .contracts import DestinationResolution, ConfirmedDestination, RouteResult
    return {cls.__name__:{'$schema':'https://json-schema.org/draft/2020-12/schema',**cls.model_json_schema()}
            for cls in (Query,EngineeringConfig,Inventory,TimeScenario,DestinationResolution,ConfirmedDestination,RouteResult)}
