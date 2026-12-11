"""Thin HTTP routes; private state and trusted card events stay on the server."""
from pathlib import Path
from fastapi import APIRouter, Depends, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from backend.app.domain.requirements import condition_cards
from backend.app.domain.listings.presentation import local_photos
from ..core.errors import ApiError
from ..schemas import (Capabilities, Metadata, CardsView, SessionView, CardEdit, MessageEdit,
    UpdateView, VersionRequest, MarketRequest, MarketView, ListingRequest, QueryView, ResultRequest,
    RecommendationView, CompareRequest, ComparisonView, DestinationView, DestinationConfirm, RoutesRequest, RoutesView)
from ..services import product
from ..services.metadata import latest_period
from ..workflow.orchestrator import observe_operation

router = APIRouter(prefix='/api/v1')
from ..sessions.dependencies import COOKIE, session_for, ensure_owner, set_session_cookie


@router.get('/health')
def health(request: Request):
    return {'status':'ok', 'service':'dwellwise-api',
            'model':'configured' if request.app.state.settings.agent_configured else 'not_configured',
            'live_search':request.app.state.settings.web_search_configured}


@router.get('/capabilities', response_model=Capabilities)
def capabilities(request: Request):
    settings = request.app.state.settings
    return Capabilities(model=settings.agent_configured,live_search=settings.web_search_configured,maps_configured=settings.maps_configured,
                        google_places_configured=bool(settings.google_maps_proxy_key),
                        current_snapshot_configured=bool(settings.inventory_path and settings.inventory_path.is_file()))


@router.get('/metadata', response_model=Metadata)
def metadata(request: Request):
    latest = latest_period(request.app.state.settings.database)
    return Metadata(areas=['Astoria', 'Long Island City', 'Sunnyside', 'Queens', 'Brooklyn', 'Manhattan', 'Bronx', 'Staten Island'],
                    layouts=['All', 'Studio', 'OneBd', 'TwoBd', 'ThreePlusBd'], latest_period=latest,
                    capabilities=capabilities(request))


@router.post('/session', response_model=SessionView)
def create_session(request: Request, response: Response):
    store = request.app.state.sessions
    # Explicit new session starts a fresh project; saved projects are retained.
    owner = ensure_owner(request,response)
    old_token = request.cookies.get(COOKIE)
    if old_token:
        store.delete(old_token)
    token, session = store.create()
    project = request.app.state.private.create_project(owner,'New home search',store.payload(session))
    store.attach(session,owner,project)
    store.repository.set_active_project(owner,project['id'])
    set_session_cookie(request,response,token)
    request.state.session = session
    return product.session_view(session, store.settings)


@router.get('/session', response_model=SessionView)
def current_session(request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return product.session_view(session, request.app.state.settings)


@router.delete('/session')
def delete_session(request: Request, response: Response):
    request.app.state.sessions.delete(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path='/')
    return {'status':'deleted'}


@router.get('/requirements/cards', response_model=CardsView)
def cards():
    return CardsView(cards=condition_cards())


def update_response(result):
    if result.status == 'version_conflict':
        return JSONResponse(status_code=409, content={**jsonable_encoder(result),
            'code':'version_conflict', 'message':'The requirements were updated elsewhere. The latest version has been loaded; review it and submit again.'})
    return result


@router.post('/requirements/cards', response_model=UpdateView)
def card_edit(body: CardEdit, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return update_response(product.edit_requirements(session, body, request.app.state.settings))


@router.post('/requirements/message', response_model=UpdateView)
def message_edit(body: MessageEdit, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return update_response(product.edit_requirements(session, body, request.app.state.settings, message=True))


@router.post('/requirements/cancel-pending', response_model=SessionView)
def cancel_pending(body: VersionRequest, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        product.check_version(session, body.state_version)
        session.pending.clear()
        return product.session_view(session, request.app.state.settings)


@router.post('/market/evidence', response_model=MarketView)
def market(body: MarketRequest, request: Request, session=Depends(session_for,scope="function")):
    return observe_operation(request,session,'market_overview',body,lambda:product.market_evidence(body, request.app.state.settings))


@router.post('/listings/query', response_model=QueryView)
def listings(body: ListingRequest, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return observe_operation(request,session,'inventory_query',body,lambda:product.query_inventory(session, body, request.app.state.settings))


@router.post('/recommendations', response_model=RecommendationView)
def recommendations(body: ResultRequest, session=Depends(session_for,scope="function")):
    with session.lock:
        result = product.get_result(session, body.reference, body.state_version)
        ranked = product.get_recommendation(session, result)
        if ranked is None:
            if session.pending:
                raise ApiError(409, 'clarification_pending', 'Resolve or withdraw the pending clarification first.')
            raise ApiError(503, 'recommendation_unavailable', 'Unit recommendations are not available for this data mode.')
        return ranked


@router.post('/comparisons', response_model=ComparisonView)
def comparisons(body: CompareRequest, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return observe_operation(request,session,'comparison',body,lambda:product.compare(session, body))


@router.post('/destinations/resolve', response_model=DestinationView)
def resolve(body: VersionRequest, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return product.resolve_destination(session, body, request.app.state.settings)


@router.post('/destinations/confirm', response_model=DestinationView)
def confirm(body: DestinationConfirm, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return product.confirm_destination(session, body, request.app.state.settings)


@router.get('/destinations', response_model=DestinationView)
def destination_state(request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return DestinationView(resolution=session.resolution, confirmed=session.destination,
                               session=product.session_view(session, request.app.state.settings))


@router.post('/commutes', response_model=RoutesView)
def commutes(body: RoutesRequest, request: Request, session=Depends(session_for,scope="function")):
    with session.lock:
        return product.commute_routes(session, body, request.app.state.settings)


@router.get('/media/{listing_id}/{index}')
def media(listing_id: str, index: int, session=Depends(session_for,scope="function")):
    row = next((row for row in product.catalog()['rows'] if str(row['listing_id']) == listing_id), None)
    paths = local_photos(row) if row else []
    if index < 0 or index >= len(paths):
        raise ApiError(404, 'media_not_found', 'Image not found.')
    # local_photos already verifies containment in the project and an existing file.
    return FileResponse(paths[index], headers={'Cache-Control':'private, max-age=300'})
