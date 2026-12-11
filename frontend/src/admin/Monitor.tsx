import {useEffect,useState} from 'react';
import {adminApi} from './api';
import {DailyChart,Meter,Waterfall,type Day} from './charts';
import type {Run} from './Evaluations';

type Project={id:string;status:string;updated_at:string};
type SpanRow={kind:string;operation:string;status:string;elapsed_ms:number;error_code:string|null;input_tokens:number|null;
  output_tokens:number|null;estimated_cost:number|null;run_id:string;timestamp?:string|null;model?:string|null};
type Task={id:string;kind:string;status:string;created_at:string;error_code:string|null;
  evaluation:{passed:boolean;source:string}|null;steps:{tool_name:string;status:string;business_status:string;error_code:string|null}[];spans:SpanRow[]};
type Report={metrics:Record<string,number|string|null>;tasks:Task[]};
type Overview={generated_at:string;totals:Record<string,number|string|null|Record<string,number>>;
  models:{model:string;calls:number}[];
  operations:{kind:string;operation:string;calls:number;errors:number;error_rate:number;p50_ms:number;p95_ms:number}[];
  error_codes:{source:string;operation:string;error_code:string;count:number}[];daily:Day[];
  recent_failures:{id:string;project_id:string;kind:string;status:string;error_code:string|null;created_at:string}[]};

const known=(value:unknown)=>typeof value==='number'?value.toLocaleString():'unknown';
const percent=(value:unknown)=>typeof value==='number'?`${Math.round(value*1000)/10}%`:'not recorded';
const seconds=(value:unknown)=>typeof value==='number'?`${(value/1000).toFixed(2)} s`:'unknown';
const usd=(value:unknown,digits=4)=>typeof value==='number'?`USD ${value.toFixed(digits)}`:'unknown';
const kindLabels:Record<string,string>={advisor_turn:'Advisor turn',market_overview:'Market evidence',inventory_query:'Sample exploration',comparison:'Candidate comparison',listing_search:'Listing search'};
const statusTone=(status:string)=>status==='completed'||status==='success'?'ok':['failed','interrupted','unavailable','error'].includes(status)?'danger':'neutral';

function Kpi({label,value,hint,tone}:{label:string;value:string;hint?:string;tone?:'bad'|'good'}) {
  return <article className={`kpi ${tone??''}`}><small>{label}</small><strong>{value}</strong>{hint&&<span>{hint}</span>}</article>;
}

function EvalTrend({onError}:{onError:(error:unknown)=>void}) {
  const [runs,setRuns]=useState<Run[]|null>(null);
  useEffect(()=>{void adminApi<Run[]>('/evals/runs').then(rows=>setRuns(rows.filter(row=>row.benchmark))).catch(onError);},[]);
  if(!runs)return null;
  const ordered=[...runs].reverse();
  const caseIds=[...new Set(ordered.flatMap(run=>run.benchmark!.cases.map(row=>row.id)))].sort();
  return <section className="panel admin-card monitor-wide"><h2>Evaluation trend (Benchmark)</h2>
    {!runs.length?<p className="muted">No Benchmark runs yet. Runs started on the "Evaluations" page appear here.</p>:<>
      <div className="table-scroll"><table><thead><tr><th>Time</th><th>Model</th><th>Repeats</th><th>Cases</th><th>Mean pass rate</th><th>Stable pass / flaky</th><th>Known cost</th><th>Code version</th></tr></thead>
        <tbody>{runs.slice(0,10).map(run=>{const s=run.benchmark!;return <tr key={run.id}><td>{new Date(run.created_at).toLocaleString()}</td>
          <td><code>{s.config.model??'—'}</code></td><td>{s.config.repeats}</td><td>{s.cases.length}</td>
          <td><Meter value={s.overall.mean_case_pass_rate??null}/></td><td>{s.overall.stable_pass_cases??'—'} / {s.overall.flaky_cases??'—'}</td>
          <td>{usd(s.overall.known_cost_usd)}</td><td><code>{(s.versions.backend_sha256??'').slice(0,8)}</code></td></tr>;})}</tbody></table></div>
      {ordered.length>1&&<details><summary>Compare runs case by case</summary><div className="table-scroll"><table><thead><tr><th>Case</th>
        {ordered.map(run=><th key={run.id}>{new Date(run.created_at).toLocaleDateString()}</th>)}</tr></thead>
        <tbody>{caseIds.map(id=><tr key={id}><td>{id}</td>{ordered.map(run=>{const row=run.benchmark!.cases.find(item=>item.id===id);
          return <td key={run.id}>{row?percent(row.pass_rate):'—'}</td>;})}</tr>)}</tbody></table></div></details>}
    </>}
  </section>;
}

function GlobalOverview({onError,onOpenProject}:{onError:(error:unknown)=>void;onOpenProject:(id:string)=>void}) {
  const [data,setData]=useState<Overview|null>(null);
  const [days,setDays]=useState(14);
  async function load(){try{setData(await adminApi<Overview>(`/overview?days=${days}`));}catch(error){onError(error);}}
  useEffect(()=>{void load();},[days]);
  if(!data)return <p role="status" className="muted">Summarising run data…</p>;
  const t=data.totals;
  const statuses=(t.task_status??{}) as Record<string,number>;
  const totalTasks=Object.values(statuses).reduce((a,b)=>a+b,0);
  return <>
    <div className="monitor-toolbar">
      <div className="segmented" role="group" aria-label="Time range">{[7,14,30].map(value=><button key={value} type="button" className={days===value?'active':''} onClick={()=>setDays(value)}>Last {value} days</button>)}</div>
      <span className="small muted">Generated {new Date(data.generated_at).toLocaleString()}</span>
      <button className="button secondary" onClick={()=>void load()}>Refresh</button>
    </div>
    <div className="kpi-grid">
      <Kpi label="Advisor turns" value={known(t.advisor_turns)} hint={`${known(t.projects)} projects · ${known(t.tasks)} tasks`}/>
      <Kpi label="Turn failure rate" value={percent(t.turn_error_rate)} tone={typeof t.turn_error_rate==='number'&&t.turn_error_rate>.2?'bad':undefined} hint="Includes exhausted budgets and failed delivery validation"/>
      <Kpi label="Model calls" value={known(t.model_calls)} hint={`${typeof t.avg_model_calls_per_turn==='number'?t.avg_model_calls_per_turn.toFixed(1):'unknown'} per turn on average`}/>
      <Kpi label="Model error rate" value={percent(t.model_error_rate)} tone={typeof t.model_error_rate==='number'&&t.model_error_rate>.1?'bad':undefined}/>
      <Kpi label="Tool calls / error rate" value={`${known(t.tool_calls)} / ${percent(t.tool_error_rate)}`} hint={`${known(t.delivery_validation_failures)} delivery validation failures`}/>
      <Kpi label="Input / output tokens" value={`${known(t.input_tokens)} / ${known(t.output_tokens)}`} hint={`Cached input ${known(t.cached_input_tokens)}`}/>
      <Kpi label="Known cost" value={usd(t.known_cost_subtotal)} hint={`Cost coverage ${percent(t.cost_coverage)}`}/>
      <Kpi label="Model P50 / P95" value={`${seconds(t.p50_model_ms)} / ${seconds(t.p95_model_ms)}`}/>
      <Kpi label="Whole turn P50 / P95" value={`${seconds(t.p50_turn_ms)} / ${seconds(t.p95_turn_ms)}`} hint={`First progress P50 ${seconds(t.p50_first_progress_ms)}`}/>
      <Kpi label="First answer text P50" value={seconds(t.p50_first_answer_ms)}/>
      <Kpi label="Rated task success rate" value={percent(t.task_success_rate)} hint={`${known(t.evaluated_tasks)} rated; finishing a run is not the same as reaching the goal`}/>
    </div>

    <div className="monitor-grid">
      <section className="panel admin-card monitor-wide"><h2>Daily task trend</h2><DailyChart days={data.daily}/></section>

      <section className="panel admin-card"><h2>Task status breakdown</h2>
        {totalTasks?<><div className="stack-bar" aria-hidden="true">{Object.entries(statuses).map(([key,count])=><span key={key} className={`tone-${statusTone(key)}`} style={{flex:count}} title={`${key} ${count}`}/>)}</div>
          <ul className="legend-list">{Object.entries(statuses).sort((a,b)=>b[1]-a[1]).map(([key,count])=><li key={key}><span className={`pill ${statusTone(key)}`}>{key}</span><span>{count}</span><span className="muted">{((count/totalTasks)*100).toFixed(1)}%</span></li>)}</ul></>
          :<p className="muted">No tasks yet.</p>}
        <h3>Model versions</h3>
        {data.models.length?<ul className="legend-list">{data.models.map(row=><li key={row.model}><code>{row.model}</code><span>{row.calls} calls</span></li>)}</ul>:<p className="muted">No model calls yet.</p>}
      </section>

      <section className="panel admin-card"><h2>Top error codes</h2>
        {data.error_codes.length?<div className="table-scroll"><table><thead><tr><th>Error code</th><th>Source</th><th>Count</th></tr></thead>
          <tbody>{data.error_codes.map((row,i)=><tr key={i}><td><code>{row.error_code}</code></td><td>{row.source==='task'?kindLabels[row.operation]??row.operation:`${row.source==='model'?'Model':'Tool'} · ${row.operation}`}</td><td>{row.count}</td></tr>)}</tbody></table></div>
          :<p className="muted">No errors recorded.</p>}
      </section>

      <section className="panel admin-card monitor-wide"><h2>Tool and model operations</h2>
        {data.operations.length?<div className="table-scroll"><table><thead><tr><th>Operation</th><th>Kind</th><th>Calls</th><th>Error rate</th><th>P50</th><th>P95</th></tr></thead>
          <tbody>{data.operations.map(row=><tr key={row.kind+row.operation}><td><code>{row.operation}</code></td><td>{row.kind==='model'?'Model':'Tool'}</td><td>{row.calls}</td>
            <td><Meter value={row.error_rate} tone={row.error_rate>0?'bad':'accent'}/></td><td>{seconds(row.p50_ms)}</td><td>{seconds(row.p95_ms)}</td></tr>)}</tbody></table></div>
          :<p className="muted">No operations recorded.</p>}
      </section>

      <EvalTrend onError={onError}/>

      <section className="panel admin-card monitor-wide"><h2>Recent unfinished tasks</h2>
        {data.recent_failures.length?<div className="table-scroll"><table><thead><tr><th>Time</th><th>Kind</th><th>Status</th><th>Error code</th><th>Project</th></tr></thead>
          <tbody>{data.recent_failures.map(row=><tr key={row.id}><td>{new Date(row.created_at).toLocaleString()}</td><td>{kindLabels[row.kind]??row.kind}</td>
            <td><span className={`pill ${statusTone(row.status)}`}>{row.status}</span></td><td><code>{row.error_code??'—'}</code></td>
            <td><button className="text-link" onClick={()=>onOpenProject(row.project_id)}>{row.project_id.slice(0,8)} · view details</button></td></tr>)}</tbody></table></div>
          :<p className="muted">No unfinished tasks.</p>}
      </section>
    </div>
    <p className="small muted">Only Span metadata and task statuses are summarised; the user's words, addresses and answers are never read. Unknown usage or cost is shown as "unknown", never counted as zero.</p>
  </>;
}

function ProjectDetail({onError,initial}:{onError:(error:unknown)=>void;initial?:string}) {
  const [projects,setProjects]=useState<Project[]>([]);
  const [project,setProject]=useState(initial??'');
  const [report,setReport]=useState<Report|null>(null);
  const [busy,setBusy]=useState(false);
  const [filter,setFilter]=useState('all');

  useEffect(()=>{void adminApi<Project[]>('/projects').then(rows=>{setProjects(rows);setProject(old=>old||rows[0]?.id||'');}).catch(onError);},[]);
  useEffect(()=>{
    if(!project)return;
    let active=true;setReport(null);
    void adminApi<Report>(`/projects/${project}/monitor`).then(row=>{if(active)setReport(row);}).catch(error=>{if(active)onError(error);});
    return ()=>{active=false;};
  },[project]);

  async function rate(task:Task,passed:boolean) {
    setBusy(true);
    try {await adminApi(`/tasks/${task.id}/evaluation`,{passed});setReport(await adminApi<Report>(`/projects/${project}/monitor`));}
    catch(error){onError(error);} finally{setBusy(false);}
  }
  const metrics=report?.metrics;
  const tasks=(report?.tasks??[]).filter(task=>filter==='all'||(filter==='failed'?task.status!=='completed':task.evaluation==null&&task.status==='completed'));
  return <>
    <div className="monitor-toolbar">
      {projects.length?<label>Project<select value={project} disabled={busy} onChange={e=>setProject(e.target.value)}>
        {projects.map(p=><option key={p.id} value={p.id}>{p.id.slice(0,8)} · {new Date(p.updated_at).toLocaleString()}</option>)}</select></label>:<p>No projects yet.</p>}
      <button className="button secondary" disabled={!project||busy} onClick={()=>void adminApi<Report>(`/projects/${project}/monitor`).then(setReport).catch(onError)}>Refresh metrics</button>
    </div>
    {metrics&&<>
      <div className="kpi-grid">
        <Kpi label="Task records" value={known(metrics.task_count)} hint={`${known(metrics.completed_tasks)} completed · ${known(metrics.failed_tasks)} failed`}/>
        <Kpi label="Model calls" value={known(metrics.model_calls)} hint={`Error rate ${percent(metrics.model_error_rate)}`}/>
        <Kpi label="Input / output tokens" value={`${known(metrics.input_tokens)} / ${known(metrics.output_tokens)}`}/>
        <Kpi label="Model P50 / P95" value={`${seconds(metrics.p50_model_ms)} / ${seconds(metrics.p95_model_ms)}`} hint={`First answer text P50 ${seconds(metrics.p50_first_answer_ms)}`}/>
        <Kpi label="Known cost" value={usd(metrics.known_cost_subtotal)} hint={`Coverage ${percent(metrics.cost_coverage)}`}/>
        <Kpi label="Project success rate (rated)" value={percent(metrics.task_success_rate)} hint={`${known(metrics.evaluated_tasks)} rated · ${known(metrics.delivery_validation_failures)} delivery validation failures`}/>
      </div>
      <div className="monitor-toolbar">
        <h2>Recent tasks</h2>
        <div className="segmented" role="group" aria-label="Task filter">{[['all','All'],['failed','Unfinished'],['unrated','To rate']].map(([key,label])=>
          <button key={key} type="button" className={filter===key?'active':''} onClick={()=>setFilter(key)}>{label}</button>)}</div>
      </div>
      {!tasks.length&&<p className="muted">No tasks match.</p>}
      <div className="task-cards">{tasks.map(task=>{
        const model=task.spans.filter(span=>span.kind==='model');
        const tokens=model.every(span=>span.input_tokens!=null&&span.output_tokens!=null)?model.reduce((sum,span)=>sum+(span.input_tokens??0)+(span.output_tokens??0),0):null;
        const total=task.spans.find(span=>span.kind==='task')?.elapsed_ms;
        return <article className="panel task-card" key={task.id}>
          <header><div><strong>{kindLabels[task.kind]??task.kind}</strong> <span className={`pill ${statusTone(task.status)}`}>{task.status}</span>
            {task.error_code&&<code className="error-code">{task.error_code}</code>}</div>
            <span className="small muted">{new Date(task.created_at).toLocaleString()}</span></header>
          <div className="task-facts"><span>Time {seconds(total)}</span><span>Model {model.length} calls</span><span>Tools {task.steps.length} steps</span><span>Tokens {known(tokens)}</span></div>
          <Waterfall spans={task.spans}/>
          {!!task.steps.length&&<details><summary>Tool steps</summary><ul>{task.steps.map((step,index)=>
            <li key={index}><code>{step.tool_name}</code> · {step.status} · {step.business_status}{step.error_code&&` · ${step.error_code}`}</li>)}</ul></details>}
          {!!task.spans.length&&<details><summary>Run details</summary><p className="small muted">Run ID: {task.spans[0].run_id}</p>
            <ul>{task.spans.map((span,index)=><li key={index}>{span.operation} · {span.status} · {seconds(span.elapsed_ms)}
              {span.kind==='model'&&` · Tokens ${known(span.input_tokens)} / ${known(span.output_tokens)} · ${span.estimated_cost==null?'cost unknown':`USD ${span.estimated_cost.toFixed(5)}`}`}
              {span.error_code&&` · ${span.error_code}`}</li>)}</ul></details>}
          {task.status==='completed'&&<div className="admin-actions">
            <span className="small">{task.evaluation?`${task.evaluation.source==='admin'?'Admin rating':'Earlier rating'}: ${task.evaluation.passed?'goal reached':'goal not reached'}`:'Not rated yet'}</span>
            <button className="button secondary" disabled={busy} onClick={()=>void rate(task,true)}>Goal reached</button>
            <button className="button secondary" disabled={busy} onClick={()=>void rate(task,false)}>Goal not reached</button>
          </div>}
        </article>;})}</div>
    </>}
  </>;
}

export default function Monitor({onError}:{onError:(error:unknown)=>void}) {
  const [view,setView]=useState<'overview'|'project'>('overview');
  const [target,setTarget]=useState<string|undefined>();
  return <section>
    <div className="segmented monitor-tabs" role="tablist" aria-label="Monitor view">
      <button type="button" role="tab" aria-selected={view==='overview'} className={view==='overview'?'active':''} onClick={()=>setView('overview')}>Global overview</button>
      <button type="button" role="tab" aria-selected={view==='project'} className={view==='project'?'active':''} onClick={()=>setView('project')}>Project details</button>
    </div>
    {view==='overview'
      ? <GlobalOverview onError={onError} onOpenProject={id=>{setTarget(id);setView('project');}}/>
      : <ProjectDetail key={target} initial={target} onError={onError}/>}
  </section>;
}
