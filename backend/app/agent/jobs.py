"""Bounded in-process streaming jobs. Disconnects never release execution locks.

Only owner/project-authorized routes attach. Completed task state is durable;
progress and provisional answer text are bounded, short-lived RAM only.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Condition,Event,Lock
import json
import time
from ..core.errors import ApiError
from ..domain.requirements import RequirementDocument
from ..domain.listings.presentation import readable_requirements
from ..repositories.private_store import now
from ..schemas import SessionView
from .loop import execute_turn
from .public import advisor_event, advisor_task
from .progress import is_chinese, progress


class StreamJob:
    def __init__(self,task_id,owner,project):
        self.task_id,self.owner,self.project=task_id,owner,project
        self.condition=Condition()
        self.events=deque(maxlen=128)
        self.sequence=0
        self.done=False
        self.cancelled=Event()
        self.touched=time.monotonic()

    def emit(self,event):
        with self.condition:
            if self.cancelled.is_set() and event['type'] not in ('result','failure'):
                return
            self.sequence+=1
            self.events.append((self.sequence,event))
            self.touched=time.monotonic()
            if event['type'] in ('result','failure'):self.done=True
            self.condition.notify_all()

    def frames(self):
        cursor=0
        while True:
            with self.condition:
                available=[item for item in self.events if item[0]>cursor]
                if not available and not self.done:
                    self.condition.wait(timeout=1)
                    available=[item for item in self.events if item[0]>cursor]
                done=self.done
            if not available:
                if done:return
                yield ': keepalive\n\n'
                continue
            for sequence,event in available:
                cursor=sequence
                yield f'id: {sequence}\ndata: '+json.dumps(event,ensure_ascii=False,allow_nan=False)+'\n\n'
            if done:return


class AgentRuns:
    def __init__(self,repository,store,settings):
        self.repository,self.store,self.settings=repository,store,settings
        self.started_at=now()
        self.lock=Lock()
        self.jobs={}
        self.executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='dwellwise-advisor')
        self.closed=False

    def close(self):
        with self.lock:self.closed=True
        self.executor.shutdown(wait=False,cancel_futures=True)

    def cancel(self,owner,task_id):
        with self.lock:
            job=self.jobs.get(task_id)
            if not job or job.owner!=owner or job.done:
                return False
            job.cancelled.set()
            return True

    def view(self,owner,session,task):
        # Build a fresh immutable view from persisted state. Replaying a completed
        # stream must not overwrite newer requirements with its old session.
        project=self.repository.project(owner,task['project_id'],payload=True)
        payload=project['payload'];document=RequirementDocument.model_validate(payload['document'])
        config=session.tools.config
        view=SessionView(document=document,pending_issues=payload.get('pending',[]),
            summary=readable_requirements(document),expires_in_seconds=self.settings.session_ttl_seconds,
            geocode_calls=payload.get('geocode_calls',0),route_calls=payload.get('route_calls',0),
            geocode_limit=config.max_geocode_calls,route_limit=config.max_route_calls,
            project_id=task['project_id'],project_title=project['title'])
        return {'task':advisor_task(task,session),'session':view.model_dump(mode='json')}

    def start(self,owner,session,task,*,client=None,parent_span_id=None,settings=None):
        with self.lock:
            if self.closed:raise ApiError(503,'service_stopping','The service is stopping. Check the task status again shortly.')
            self.jobs={key:job for key,job in self.jobs.items() if not job.done or time.monotonic()-job.touched<300}
            old=self.jobs.get(task['id'])
            if old and not old.done:return old
            task=self.repository.task(owner,task['id'])
            if task['status']=='pending' and task['created_at']<self.started_at:
                task=self.repository.transition(owner,task['id'],'pending','interrupted',error_code='service_restarted')
            if task['status']!='pending':
                job=StreamJob(task['id'],owner,task['project_id'])
                job.emit({'type':'result','replayed':True,'view':self.view(owner,session,task)})
                return job
            if sum(not job.done for job in self.jobs.values())>=4:
                raise ApiError(429,'agent_busy','Another task is already running. Wait for it or open the existing task.')
            job=StreamJob(task['id'],owner,task['project_id']);self.jobs[task['id']]=job
            job.chinese=is_chinese((task.get('arguments') or {}).get('text',''))
            job.emit({'type':'accepted','task_id':task['id'],'message':progress('accepted',job.chinese)})
            self.executor.submit(self._run,job,session,client,parent_span_id,settings or self.settings)
            return job

    def _run(self,job,session,client,parent_span_id,settings):
        try:self._execute(job,session,client,parent_span_id,settings)
        except Exception:
            job.emit({'type':'failure','code':'state_unavailable','message':progress('state_unavailable',getattr(job,'chinese',True))})

    def _execute(self,job,session,client,parent_span_id,settings):
        owner=job.owner
        # This worker, rather than the HTTP connection, owns the mutex until all
        # model calls and persistence finish. A disconnect cannot permit races.
        with self.store.request_lock(job.project),self.store.project_lock(job.project):
            task=self.repository.task(owner,job.task_id)
            try:
                project=self.store.refresh(session)
                if project['status']!='active':raise ApiError(409,'project_archived','This project is archived.')
                if hasattr(client,'for_stream'):
                    client=client.for_stream(job.cancelled)
                task=execute_turn(self.repository,self.store,session,task,settings,client=client,
                    parent_span_id=parent_span_id,on_event=lambda event:job.emit(advisor_event(event)),cancelled=job.cancelled)
            except Exception as error:
                code=error.code if isinstance(error,ApiError) else 'agent_execution_error'
                task=self.repository.task(owner,job.task_id)
                if task['status'] in ('pending','running'):
                    task=self.repository.transition(owner,job.task_id,task['status'],'failed',error_code=code)
            try:view=self.view(owner,session,task)
            except Exception:
                # No raw exception, private data or automatic retry on failure.
                job.emit({'type':'progress','stage':'state_unavailable','message':progress('stopped',getattr(job,'chinese',True))})
                view={'task':advisor_task(task),'session':None}
            job.emit({'type':'result','replayed':False,'view':view})
