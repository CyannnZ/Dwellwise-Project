"""Responses API adapter. No SDK retries, provider-side storage, or raw error logging."""
from dataclasses import dataclass, field
import time


@dataclass
class ModelReply:
    output: list[dict] = field(default_factory=list)
    text: str = ''
    status: str = 'completed'
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    model: str | None = None
    first_output_ms: float | None = None
    # 'allowed_tools' (fixed catalog + allow list) or 'dynamic' (per-call list).
    tool_mode: str | None = None
    # The provider refused allowed_tools and this reply came from the per-call fallback.
    catalog_rejected: bool = False


class ModelError(Exception):
    def __init__(self, code, detail=None):
        self.code = code
        # Error classification only (HTTP status, provider error type/code, parameter path); never message text.
        self.detail = detail or []
        super().__init__(code)


SDK_ONLY_FIELDS = ('parsed_arguments', 'parsed')


def replayable(item):
    """An output item as it can be sent back as input. The SDK adds client-side fields (e.g.
    parsed_arguments for strict function calls) that the API rejects as unknown parameters."""
    value = item.model_dump(mode='json', exclude_none=True)
    for key in SDK_ONLY_FIELDS:
        value.pop(key, None)
    return value


def status_detail(exc):
    """'http_400', the provider's error type/code and the parameter it names, as plain identifiers."""
    import re
    body = getattr(exc, 'body', None)
    error = body.get('error', body) if isinstance(body, dict) else {}
    error = error if isinstance(error, dict) else {}
    parts = [f'http_{getattr(exc, "status_code", "unknown")}']
    for key in ('type', 'code', 'param'):
        value = re.sub(r'[^a-z0-9_.:]', '_', str(error.get(key) or '').lower().replace('[', '.').replace(']', ''))[:80]
        if value:
            parts.append(f'{key}:{value}')
    return parts


class OpenAIClient:
    def __init__(self, settings):
        self.settings = settings
        self._client=None
        import threading
        self._lock=threading.Lock()

    def close(self):
        if self._client is not None:
            self._client.close()
            self._client=None

    def complete(self, *, instructions, messages, tools, schema, timeout, max_output_tokens,on_delta=None,catalog=None):
        """tools: the functions this call may use. catalog: optional fixed list of every function;
        when given, it is sent instead and tools becomes the provider-enforced allow list, so the
        prompt prefix stays identical across calls. A provider that rejects allowed_tools gets one
        immediate resend with the per-call list (a rejected request is not run or billed)."""
        try:
            return self._complete(instructions=instructions,messages=messages,tools=tools,schema=schema,timeout=timeout,
                max_output_tokens=max_output_tokens,on_delta=on_delta,catalog=catalog)
        except ModelError as error:
            if catalog is None or error.code!='model_api_error' or not any('tool' in part for part in error.detail if part.startswith('param:')) \
                    or 'http_400' not in error.detail:
                raise
        reply=self._complete(instructions=instructions,messages=messages,tools=tools,schema=schema,timeout=timeout,
            max_output_tokens=max_output_tokens,on_delta=on_delta,catalog=None)
        reply.catalog_rejected=True
        return reply

    def _complete(self, *, instructions, messages, tools, schema, timeout, max_output_tokens,on_delta,catalog):
        try:
            import openai
        except ImportError:
            raise ModelError('model_sdk_missing') from None
        if catalog is not None:
            sent,mode=catalog,'allowed_tools'
            # An empty allow list (closeout) is tool_choice none over the same catalog.
            choice={'type':'allowed_tools','mode':'auto','tools':[{'type':'function','name':item['name']} for item in tools]} if tools else 'none'
        else:
            sent,mode,choice=tools,'dynamic','auto' if tools else 'none'
        try:
            if self._client is None:
                self._client=openai.OpenAI(api_key=self.settings.openai_api_key,
                    base_url='https://api.openai.com/v1',timeout=timeout,max_retries=0)
            # The fixed instructions go first as a developer message, not in `instructions`: probed
            # 2026-12-01 with identical requests, `instructions` was never cached (4.4k of 14.8k tokens)
            # while a leading developer message was (14.8k of 14.8k). Same authority, same order.
            arguments=dict(model=self.settings.openai_model,
                    input=[{'role':'developer','content':instructions},*messages], tools=sent,
                    parallel_tool_calls=False, max_output_tokens=max_output_tokens,
                    tool_choice=choice,
                    store=False, include=['reasoning.encrypted_content'],
                    text={'format':{'type':'json_schema','name':'dwellwise_agent_reply',
                                    'strict':True,'schema':schema}},timeout=timeout,
                    # A fixed routing key keeps the shared instruction prefix on one cache;
                    # it carries no user, project or session data.
                    prompt_cache_key='dwellwise-advisor')
            effort=getattr(self.settings,'agent_reasoning_effort',None)
            if effort:arguments['reasoning']={'effort':effort}
            first_output_ms=None
            started=time.monotonic()
            if on_delta is None:
                response=self._client.responses.create(**arguments)
            else:
                with self._client.responses.stream(**arguments) as stream:
                    for event in stream:
                        if event.type=='response.output_text.delta':
                            if first_output_ms is None:first_output_ms=(time.monotonic()-started)*1000
                            on_delta(event.delta)
                    response=stream.get_final_response()
        except openai.AuthenticationError:
            raise ModelError('model_authentication_failed') from None
        except openai.RateLimitError:
            raise ModelError('model_quota_or_rate_limit') from None
        except openai.APITimeoutError:
            raise ModelError('model_timeout') from None
        except openai.APIConnectionError:
            raise ModelError('model_connection_failed') from None
        except openai.APIStatusError as exc:
            raise ModelError('model_api_error', status_detail(exc)) from None
        usage = response.usage
        details = getattr(usage,'input_tokens_details',None)
        return ModelReply(output=[replayable(item) for item in response.output],
            text=response.output_text, status=response.status,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            cached_input_tokens=getattr(details,'cached_tokens',None),model=getattr(response,'model',None),first_output_ms=first_output_ms,
            tool_mode=mode)


    def web_search(self, *, instructions, message, schema, allowed_domains, max_tool_calls,
                   context_size, timeout, max_output_tokens, reasoning_effort=None):
        """Isolated hosted search call: only web_search, no host function tools.

        Page text can therefore never trigger Dwellwise tools. The provider-side
        limits are best effort; the host reserves and settles its own budget.
        """
        try:
            import openai
        except ImportError:
            raise ModelError('model_sdk_missing') from None
        # Area searches of one listing search run in parallel threads: create the client once.
        with self._lock:
            if self._client is None:
                self._client=openai.OpenAI(api_key=self.settings.openai_api_key,
                    base_url='https://api.openai.com/v1',timeout=timeout,max_retries=0)
        tool={'type':'web_search','search_context_size':context_size,
              'user_location':{'type':'approximate','country':'US','city':'New York','region':'New York',
                               'timezone':'America/New_York'}}
        if allowed_domains:
            # Optional provider-side restriction. Empty means open web.
            tool['filters']={'allowed_domains':list(allowed_domains)}
        extra={'reasoning':{'effort':reasoning_effort}} if reasoning_effort else {}
        try:
            response=self._client.responses.create(model=self.settings.for_search().openai_model,instructions=instructions,**extra,
                input=[{'role':'user','content':message}],tools=[tool],tool_choice='auto',
                max_tool_calls=max_tool_calls,parallel_tool_calls=False,max_output_tokens=max_output_tokens,
                store=False,include=['web_search_call.action.sources'],
                text={'format':{'type':'json_schema','name':'dwellwise_listing_leads','strict':True,'schema':schema}},
                timeout=timeout)
        except openai.AuthenticationError:
            raise ModelError('model_authentication_failed') from None
        except openai.RateLimitError:
            raise ModelError('model_quota_or_rate_limit') from None
        except openai.APITimeoutError:
            raise ModelError('model_timeout') from None
        except openai.APIConnectionError:
            raise ModelError('model_connection_failed') from None
        except openai.APIStatusError as exc:
            raise ModelError('model_api_error', status_detail(exc)) from None
        usage = response.usage
        details = getattr(usage,'input_tokens_details',None)
        return ModelReply(output=[item.model_dump(mode='json',exclude_none=True) for item in response.output],
            text=response.output_text, status=response.status,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            cached_input_tokens=getattr(details,'cached_tokens',None),model=getattr(response,'model',None))


def function_tools(catalog):
    # Optional/defaulted parameters stay optional. Host Pydantic validation is mandatory.
    return [{'type':'function','name':item['name'],'description':item['description'],
             'parameters':item['input_schema'],'strict':False} for item in catalog]
