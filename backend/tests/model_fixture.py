"""Deterministic model choices exercise the real loop and real tool/reducer code."""
from dataclasses import replace
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.core.config import Settings
from backend.app.llm.client import ModelReply, ModelError, OpenAIClient
from backend.app.observability.telemetry import metrics


def call(name,arguments=None,call_id=None):
    return ModelReply(output=[{'type':'function_call','call_id':call_id or secrets.token_hex(8),
        'name':name,'arguments':json.dumps(arguments or {})}],input_tokens=100,output_tokens=30,cached_input_tokens=0)


def final(answer='可以先了解市场。',**extra):
    return ModelReply(text=json.dumps({'disposition':'answer','answer':answer,'evidence_refs':[],
        'candidate_ids':[],'questions':[],
        'understanding':[{'source_ref':'s1','interpretation':'用户提出租房问题','field':None,'status':'context','question':None}],
        'remaining_work':[],'pending_changes':[],**extra}),input_tokens=150,output_tokens=60,cached_input_tokens=20)


class ScriptedModel:
    def __init__(self,*steps):
        self.steps=list(steps);self.requests=[]

    def complete(self,**request):
        self.requests.append(request)
        step=self.steps.pop(0)
        if isinstance(step,Exception):raise step
        reply=step(request) if callable(step) else step
        # Test shorthand s1/s2 is rebound to THIS request's host identifiers.
        context=json.loads(request['messages'][0]['content']).get('task_context', {})
        mapping={f's{i+1}':item['source_ref'] for i,item in enumerate(context.get('source_segments',[]))}
        if reply.text:
            body=json.loads(reply.text)
            for item in body.get('understanding',[]):item['source_ref']=mapping.get(item['source_ref'],item['source_ref'])
            reply.text=json.dumps(body)
        for output in reply.output:
            if output.get('type')=='function_call':
                body=json.loads(output['arguments'])
                for item in body.get('understanding',[]):item['source_ref']=mapping.get(item['source_ref'],item['source_ref'])
                output['arguments']=json.dumps(body)
        return reply


def feedback(request):
    return [json.loads(item['output']) for item in request['messages'] if item.get('type')=='function_call_output']
