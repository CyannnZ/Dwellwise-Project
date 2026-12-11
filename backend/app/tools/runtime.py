"""Single typed entry for model requests and separate trusted workflow execution."""
from collections import OrderedDict
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import hashlib
import secrets
import time
from pydantic import ValidationError
from backend.app.domain.requirements.updates import UpdateRequest
from backend.app.repositories.market import DataStore
from data_pipeline.tracing import TraceSession
from ..core.errors import ApiError
from . import handlers
from .contracts import ToolRequest, ToolResult
from .registry import REGISTRY
from ..workflow.advisor_intake import LISTING_TOOLS, SAMPLE_TOOLS, samples_approved


@lru_cache(maxsize=64)
def _input_schema(model):
    """Only class-level schemas are shared. Re-evaluate permissions on every call."""
    return model.model_json_schema()


class ToolRuntime:
    """One instance per host task; session, permission and paths never come from JSON.

    This class does not select actions or run a model loop. Existing HTTP routes
    retain their trusted UI boundary; no generic tool-execution route is added.
    """
    def __init__(self, context):
        if context.session.tools is None:
            raise ValueError('Use a host session with existing CommuteTools')
        self.context = context
        self.trace = TraceSession(context.settings.trace_dir / ('tools-' + secrets.token_hex(16) + '.jsonl'))
        self.trace.task_id = context.session.task_id
        files = sorted(Path(__file__).parent.glob('*.py'))
        self.boundary_sha256 = hashlib.sha256(b''.join(path.name.encode() + path.read_bytes() for path in files)).hexdigest()
        self.calls = 0
        self.records = OrderedDict()
        self.proposals = OrderedDict()
        self.evidence_cache = {}
        self.advisor_place_search_started = False
        self.place_search_plan = None
        self.web_search_started = False
        self.state_version = context.session.document.version

    @staticmethod
    def new_reference():
        return secrets.token_hex(16)

    def public_store(self):
        return DataStore(self.context.settings.database)

    def _availability(self, spec, arguments=None):
        context = self.context
        if spec.handler is None:
            return False, 'not_implemented'
        if spec.name == 'compare_homes' and (not context.advisor_turn or not context.session.shown_listings):
            return False, 'shown_listings_required'
        if context.advisor_turn and spec.name in LISTING_TOOLS and not samples_approved(context.session):
            return False, 'advisor_review_required'
        # Users get recommendations from current web listings only. Historical samples stay a
        # developer/admin debugging tool; an advisor turn can neither query nor rank them.
        if context.advisor_turn and spec.name in SAMPLE_TOOLS and not self._web_candidates(spec, arguments):
            return False, 'live_listings_only'
        if spec.capability == 'live_search':
            if getattr(self, 'search_paused', False):
                return False, 'search_paused_this_turn'
            if not context.advisor_turn or context.search_client is None:
                return False, 'host_permission_required'
            if not context.settings.web_search_configured:
                return False, 'web_search_not_configured'
        if spec.capability == 'travel':
            if not context.travel_authorized:return False, 'host_permission_required'
        if spec.capability == 'listing_commute':
            if not context.advisor_turn:
                return False, 'host_permission_required'
            provider = context.session.tools.provider
            if getattr(provider, 'name', None) != 'TravelTime' or not provider.available:
                return False, 'maps_not_configured'
            slot = context.session.document.requirements.destination
            if slot.status != 'active' or not slot.confirmed:
                return False, 'destination_required'
        if spec.capability == 'advisor_places':
            if not context.source_segments:
                return False, 'host_permission_required'
            if not context.settings.google_maps_proxy_key and not (context.settings.maps_configured and context.session.tools.provider.available):
                return False, 'maps_not_configured'
        if spec.capability in ('geocoding', 'routes'):
            if context.maps.destination_version != context.session.document.requirements.destination.version:
                return False, 'host_permission_required'
            if spec.capability == 'geocoding' and not context.maps.allow_geocoding:
                return False, 'host_permission_required'
            if spec.capability == 'routes':
                if (context.maps.route_reference is None or context.maps.route_scenario is None or
                        not context.maps.allowed_modes):
                    return False, 'host_permission_required'
                if arguments is not None and arguments.reference != context.maps.route_reference:
                    return False, 'host_permission_required'
            if not context.session.tools.provider.available:
                return False, 'maps_not_configured'
        if spec.name == 'query_candidate_inventory' and context.inventory_mode == 'current_sample':
            if not context.settings.inventory_path or not context.settings.inventory_path.is_file():
                return False, 'inventory_unavailable'
        return True, None

    def _web_candidates(self, spec, arguments):
        """Whether this call (or, when listing tools, any current-version result) is a web-search
        batch. Web batches are not centred on the map point, so they need no current point."""
        if spec.name not in ('request_recommendations', 'compare_candidates'):
            return False
        results = self.context.session.results
        version = self.context.session.document.version
        if arguments is None:
            return any(row.get('source') == 'web_search' and row['version'] == version for row in results.values())
        stored = results.get(getattr(arguments, 'reference', None))
        return bool(stored and stored.get('source') == 'web_search')

    def catalog(self):
        """Full status catalogue for host/developer use, including planned steps."""
        with self.context.session.lock:
            rows = []
            for spec in REGISTRY.values():
                available, reason = self._availability(spec)
                rows.append({**spec.metadata(), 'available':available, 'unavailable_reason':reason})
            return rows

    def model_tools(self,*,include_output_schema=True,exclude=frozenset(),check_availability=True):
        """Provider-neutral schemas for implemented tools; by default only the currently allowed ones.
        check_availability=False lists every implemented tool in registry order (the fixed catalog
        that keeps the prompt prefix cacheable); calls are still checked per call by _execute."""
        rows=[]
        with self.context.session.lock:
            for spec in REGISTRY.values():
                if spec.audience!='model' or spec.name in exclude:continue
                if spec.handler is None:continue
                if check_availability and not self._availability(spec)[0]:continue
                row={'name':spec.name,'description':spec.description+(' Limitation: '+spec.limitation if spec.limitation else ''),
                     'input_schema':deepcopy(_input_schema(spec.input_model)),'implementation':spec.implementation}
                if include_output_schema:row['output_schema']=ToolResult[spec.output_model].model_json_schema()
                rows.append(row)
        return rows

    def invoke(self, request):
        """Untrusted/model-facing entry. No caller, policy or approval JSON is accepted."""
        return self._execute(request, 'model')

    def run_workflow_step(self, request, *, approved_request=None):
        """Trusted Python host only. Never expose this method as a model/HTTP tool."""
        return self._execute(request, 'workflow', approved_request=approved_request)

    def _execute(self, raw_request, audience, *, approved_request=None):
        with self.context.session.lock:
            session = self.context.session
            if self.state_version != session.document.version:
                self.records.clear()
                self.state_version = session.document.version
            start = time.perf_counter()
            spec, parsed, payload = None, None, None
            validation_errors=[]
            status, business, error_code = 'success', 'available', None
            data_mode, evidence_refs, limitations = 'not_executed', [], []
            self.calls += 1
            phase = 'request'
            try:
                request = ToolRequest.model_validate(raw_request)
                spec = REGISTRY.get(request.tool_name)
                if spec is None:
                    raise ApiError(422, 'unknown_tool', 'Tool not registered.')
                if spec.audience != audience:
                    raise ApiError(403, 'workflow_only' if spec.audience == 'workflow' else 'model_tool_only', 'This call boundary is not allowed.')
                if self.calls > self.context.max_calls:
                    raise ApiError(429, 'call_budget_exceeded', 'The tool call limit for this task has been reached.')
                if request.expected_state_version != session.document.version:
                    raise ApiError(409, 'version_conflict', 'The requirements version changed. Please reload.')
                if spec.handler is None:
                    raise ApiError(503, 'not_implemented', 'This capability is not implemented yet.')
                phase = 'arguments'
                parsed = spec.input_model.model_validate(request.arguments)
                available, reason = self._availability(spec, parsed)
                if not available:
                    raise ApiError(503, reason, 'This capability is currently unavailable.')
                if approved_request is not None and not isinstance(approved_request, UpdateRequest):
                    raise ApiError(403, 'approval_required', 'Approval must come from an UpdateRequest built by the trusted host.')
                phase = 'handler'
                raw_payload = getattr(handlers, spec.handler)(self, parsed, approved_request)
                phase = 'output'
                payload = spec.output_model.model_validate(raw_payload)
                business, data_mode, evidence_refs = self._classify(spec.name, parsed, payload)
                limitations = [spec.limitation] if spec.limitation else []
                if hasattr(payload, 'limitations'):
                    limitations += payload.limitations
            except ApiError as error:
                error_code = error.code
                status = 'unavailable' if error.status == 503 else 'rejected'
                business = error.code
            except ValidationError as error:
                status, business, error_code = ('error', 'invalid_tool_result', 'invalid_tool_result') if phase == 'output' else ('rejected', 'invalid_input', 'invalid_input')
                if phase!='output':
                    # No submitted values, exception text, credentials or ctx.
                    validation_errors=[{'field':'.'.join(str(p) for p in item['loc']),
                        'code':item['type'],'hint':'Use the declared input schema and host market catalog; provide one area scope and YYYY-MM month.'}
                        for item in error.errors()[:8]]
            except (ValueError, TypeError):
                status, business, error_code = 'rejected', 'invalid_input', 'invalid_input'
            except OSError:
                status, business, error_code = 'unavailable', 'data_unavailable', 'data_unavailable'
            except Exception:
                status, business, error_code = 'error', 'tool_execution_failed', 'tool_execution_failed'
            if status != 'success':
                payload, data_mode, evidence_refs = None, 'unknown' if phase in ('handler', 'output') else 'not_executed', []
                limitations = ['The operation did not succeed. If a write failed, re-read the state and reuse the same idempotent request.']
            if self.state_version != session.document.version:
                self.records.clear()
                self.state_version = session.document.version
            result_ref = self.new_reference() if status == 'success' else None
            step = self.trace.step
            try:
                step = self.trace.record_tool(tool_name=spec.name if spec else 'unregistered_tool', audience=audience,
                    execution_status=status, business_status=business, state_version=session.document.version,
                    data_mode=data_mode, error_code=error_code, elapsed_ms=(time.perf_counter()-start)*1000,
                    boundary_sha256=self.boundary_sha256)
            except OSError:
                status, business, error_code = 'unavailable', 'trace_unavailable', 'trace_unavailable'
                payload, result_ref, evidence_refs, data_mode = None, None, [], 'unknown'
                limitations = ['The trace store is unavailable, so it cannot be confirmed that the operation did not happen. Re-read the session state.']
            result_class = ToolResult[spec.output_model] if spec and spec.output_model else ToolResult
            result = result_class(tool_name=spec.name if spec else 'unregistered_tool', execution_status=status,
                business_status=business, state_version=session.document.version, result_ref=result_ref,
                data_mode=data_mode, payload=payload, evidence_refs=evidence_refs, limitations=limitations,
                error_code=error_code,validation_errors=validation_errors, run_id=self.trace.run_id, task_id=self.trace.task_id, step=step)
            if result_ref:
                self.records[result_ref] = result.model_copy(deep=True)
                while len(self.records) > 32:
                    self.records.popitem(last=False)
            return result

    def _classify(self, name, arguments, payload):
        if name == 'compare_homes':
            return payload.status, 'synthetic_fixture' if payload.simulated else 'authorized_snapshot', []
        if name.startswith('travel_'):
            requests = [payload.request_id]
            if name == 'travel_find_destination':
                requests.insert(0, payload.earlier_request_id)
            source = 'google_places' if payload.provider == 'Google Maps' else 'traveltime'
            mode = 'geocoding' if payload.provider == 'Google Maps' else 'current_route_scenario'
            return payload.status, 'synthetic_fixture' if payload.simulated else mode, [source+':'+ref for ref in requests if ref]
        if name == 'listing_commute':
            return (payload.status, 'synthetic_fixture' if payload.simulated else 'current_route_scenario',
                    ['traveltime:' + ref for ref in payload.request_ids])
        if name in ('get_market_evidence_batch','query_market_comparison'):
            refs=[item.evidence.snapshot_id+':'+source['id'] for item in payload.items if item.evidence for source in item.evidence.sources]
            return ('batch_evidence' if all(item.status=='success' for item in payload.items) else 'partial_evidence'),self.context.evidence_data_mode,refs
        if name == 'get_market_evidence':
            statuses = [payload.market['status'], payload.knowledge['status']]
            requested = [value for value in statuses if value != 'not_requested']
            status = requested[0] if len(set(requested)) == 1 else 'partial_evidence' if requested else 'not_requested'
            refs = [payload.snapshot_id + ':' + row['id'] for row in payload.sources]
            return status, self.context.evidence_data_mode, refs
        if name == 'compare_living_options':
            found = [option.evidence_id for option in payload.options if option.evidence_id]
            return ('living_options' if found else 'evidence_gap'), self.context.evidence_data_mode, list(dict.fromkeys(found))
        if name == 'propose_requirement_update':
            return 'intent_only', 'private_session', []
        if name == 'apply_requirement_update':
            return payload.status, 'private_session', []
        if name == 'get_requirements':
            return 'available', 'private_session', []
        if name in ('resolve_destination', 'confirm_destination'):
            return payload.resolution.status if name == 'resolve_destination' else 'confirmed', 'geocoding', []
        if name == 'query_commutes':
            return 'route_results', 'current_route_scenario', []
        if name == 'search_listing_pages':
            return payload.status, 'live_web_search', ['web:' + lead.lead_ref for lead in payload.leads]
        if name == 'query_candidate_inventory':
            return 'available' if payload.rows else 'no_results', payload.mode, []
        stored = self.context.session.results.get(arguments.reference)
        mode = ('live_web_search' if stored and stored.get('source') == 'web_search' else
                stored['query']['query'].mode if stored else self.context.inventory_mode)
        if name in ('assess_and_recommend', 'request_recommendations'):
            status = 'available' if payload.recommended_ids else 'pending_verification' if payload.pending_ids else 'no_results'
            return status, mode, []
        return 'available', mode, []
