"""Explicit project-bound UI actions through the registered tools boundary."""
from fastapi import APIRouter, Depends, Request, Response
from ..sessions.dependencies import session_for, session_identity
from ..domain.market.travel_contracts import NearbySearch, PlaceSearch, PlaceConfirmation, TravelSearch, TravelView, StaticMapRequest
from ..domain.market.google_places import GooglePlaces
from ..tools.travel import live_place
from ..tools.context import ToolContext
from ..tools.runtime import ToolRuntime
from ..core.errors import ApiError

router=APIRouter(prefix='/api/v1/travel',tags=['travel'])


def run(name,body,request,session):
    with session.lock:
        runtime=ToolRuntime(ToolContext(session,request.app.state.settings,travel_authorized=True))
        result=runtime.run_workflow_step({'tool_name':name,'expected_state_version':session.document.version,
                                          'arguments':body.model_dump(mode='json')})
        if result.payload is None:raise ApiError(409,result.error_code or 'travel_failed','The place or route request did not finish. Check the input, the location confirmation and the service configuration.')
        return result.payload


@router.post('/places',response_model=TravelView)
def search(body:PlaceSearch,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_search_places',body,request,session)


@router.post('/static-map', response_class=Response, responses={200:{'content':{'image/png':{}}}})
def static_map(body: StaticMapRequest, request: Request):
    """Claim one preview per live candidate without holding a project lock during network I/O."""
    _, session = session_identity(request)
    with session.lock:
        if not session.project_id or request.headers.get('x-dwellwise-project') != session.project_id:
            raise ApiError(409, 'project_changed', 'Reopen the current project.')
        place = live_place(session, body.ref)
        if not place or place.provider != 'Google Maps' or place.simulated or not place.precise or place.confirmed:
            raise ApiError(410, 'place_unavailable', 'This map preview is no longer available.')
        if place._map_requested:
            raise ApiError(409, 'preview_requested', 'This preview has already been requested.')
        place._map_requested = True
        point = place.point
    view, image = GooglePlaces(request.app.state.settings).static_map(point, compact=body.compact, language=body.language)
    if not image or view.status != 'ok':
        raise ApiError(429 if view.status == 'limit_reached' else 503, 'map_unavailable', 'Map preview unavailable.')
    return Response(image, media_type='image/png', headers={'X-Content-Type-Options':'nosniff'})


@router.post('/nearby',response_model=TravelView)
def nearby(body:NearbySearch,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_nearby',body,request,session)


@router.post('/confirm',response_model=TravelView)
def confirm(body:PlaceConfirmation,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_confirm_place',body,request,session)


@router.post('/isochrone',response_model=TravelView)
def isochrone(body:TravelSearch,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_isochrone',body,request,session)


@router.post('/matrix',response_model=TravelView)
def matrix(body:TravelSearch,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_matrix',body,request,session)


@router.post('/route',response_model=TravelView)
def route(body:TravelSearch,request:Request,session=Depends(session_for,scope='function')):
    return run('travel_route',body,request,session)
