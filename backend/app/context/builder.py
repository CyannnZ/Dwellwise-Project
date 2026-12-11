"""Per-task data, never instructions; do not persist the full context in trace logs."""
import json
from ..core.errors import ApiError

RECENT_MESSAGES = 10
ASSISTANT_CHARS = 600


def build_context(repository, session, task, *, max_characters=16000):
    if (task['project_id'] != session.project_id or task['owner_id'] != session.owner_id or
            task['state_version'] != session.document.version):
        raise ApiError(409,'context_stale','The project or requirements version of this task does not match.')
    memories = repository.memories(session.owner_id,session.project_id)
    context = {'schema_version':'dwellwise.task_context.v1','project_id':session.project_id,
               'task_id':task['id'],'goal':task['goal'],'kind':task['kind'],
               'requirements':{'version':session.document.version,'requirements':session.document.requirements.model_dump(mode='json')},
               'pending_issues':[issue.model_dump(mode='json') for issue in session.pending],
               'memories':[],'recent_messages':[], 'evidence':[], 'request_notes':[],
               'data_is_untrusted':True,'truncated':False,
               'budget':{'unit':'characters','limit':max_characters,'used':0,
                         'token_count':None,'note':'Character budget is not a measured model token count.'}}
    # Hard requirements are never truncated. An oversized base requires a new scope.
    def length():
        return len(json.dumps(context,ensure_ascii=False))
    if length() > max_characters:
        raise ApiError(422,'context_budget','The requirements state exceeds the context budget. Narrow the task.')
    for note in reversed(session.request_notes[-24:]):
        context['request_notes'].insert(0,note)
        if length()>max_characters-16:
            context['request_notes'].pop(0);context['truncated']=True
    # Explicit language/style and recent project memories first, no behavior learning.
    ordered = sorted(memories,key=lambda item:(item['category'] in ('language','communication_preference'),item['updated_at']),reverse=True)
    for item in ordered[:20]:
        record = {key:item[key] for key in ('id','scope','category','content','source','revision','expires_at')}
        context['memories'].append(record)
        if length()>max_characters-16:
            context['memories'].pop();context['truncated']=True
    # Long replies are shortened, never dropped, so the model still sees what it asked.
    for message in reversed(session.messages[-RECENT_MESSAGES:]):
        text=message.get('text','')
        if message.get('role')=='assistant' and len(text)>ASSISTANT_CHARS:
            message={**message,'text':text[:ASSISTANT_CHARS].rstrip()+'…'}
        context['recent_messages'].insert(0,message)
        if length()>max_characters-16:
            context['recent_messages'].pop(0);context['truncated']=True
    context['budget']['used'] = length()
    context['budget']['used'] = length()
    if length()>max_characters:
        raise ApiError(422,'context_budget','The context exceeds the current budget. Narrow the task.')
    return context
