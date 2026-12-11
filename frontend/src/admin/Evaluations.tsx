import {Fragment,useEffect,useState} from 'react';
import {adminApi} from './api';
import ReviewPanel from './Reviews';
import {Meter} from './charts';
import {BrowserSuites,SearchSamples,Skills} from './Evidence';

type Suite={id:string;label:string;input?:string};
type Check={id:string;type:string;must?:string;must_not?:string;[key:string]:unknown};
type Case={id:string;description:string;status?:string;category?:string;summary?:string;capabilities?:string[];market?:string;
  input?:unknown;rubric?:Check[];review_notes?:string|null;judge_context?:string|null;revision?:string};

// One editable check: judge checks as must/must-not text, deterministic ones as their JSON spec.
type DraftCheck={id:string;type:string;mode:'must'|'must_not';text:string;json:string};
function draftCheck(check:Check):DraftCheck{
  const {id,type,must,must_not,...rest}=check;
  return {id,type,mode:must_not!==undefined?'must_not':'must',text:String(must??must_not??''),json:JSON.stringify(rest)};
}
function finalCheck(item:DraftCheck):Check{
  let spec:Record<string,unknown>;
  // Judge checks keep their other keys (e.g. which turn is graded) unchanged.
  if(item.type==='judge')return {...JSON.parse(item.json||'{}'),id:item.id.trim(),type:'judge',[item.mode]:item.text};
  try{spec=JSON.parse(item.json||'{}');}catch{throw new Error(`The JSON for check ${item.id} is not valid`);}
  return {...spec,id:item.id.trim(),type:item.type};
}

function CaseReview({item,onDone,onError}:{item:Case;onDone:()=>Promise<void>;onError:(error:unknown)=>void}) {
  const [editing,setEditing]=useState(false);
  const [busy,setBusy]=useState(false);
  const [note,setNote]=useState('');
  const [title,setTitle]=useState(item.description);
  const [summary,setSummary]=useState(item.summary??'');
  const [turns,setTurns]=useState<string[]>(Array.isArray(item.input)?item.input.map(String):[]);
  const [context,setContext]=useState(item.judge_context??'');
  const [notes,setNotes]=useState(item.review_notes??'');
  const [checks,setChecks]=useState<DraftCheck[]>((item.rubric??[]).map(draftCheck));
  async function send(path:string,body:Record<string,unknown>,method='POST'){
    setBusy(true);
    try{await adminApi(path,{revision:item.revision,...body},method);setEditing(false);setNote('');await onDone();}
    catch(error){onError(error);}
    finally{setBusy(false);}
  }
  function save(event:React.FormEvent){
    event.preventDefault();
    let rubric:Check[];
    try{rubric=checks.map(finalCheck);}catch(error){onError(error);return;}
    void send(`/evals/cases/${item.id}`,{title,checks_summary:summary,turns,judge_context:context,review_notes:notes,checks:rubric},'PUT');
  }
  const patch=(index:number,change:Partial<DraftCheck>)=>setChecks(old=>old.map((row,i)=>i===index?{...row,...change}:row));
  if(!editing)return <div className="case-review">
    <label>Review note (optional)<input value={note} maxLength={2000} onChange={event=>setNote(event.target.value)} placeholder="e.g. grading criteria checked"/></label>
    <div className="admin-actions">
      <button className="button primary" disabled={busy||item.status==='approved'&&!note.trim()} onClick={()=>void send(`/evals/cases/${item.id}/approve`,{note:note||null})}>
        {item.status==='approved'?'Approve again':'Approve'}</button>
      <button className="button secondary" disabled={busy} onClick={()=>setEditing(true)}>Edit</button>
    </div></div>;
  return <form className="case-editor" onSubmit={save}>
    <p className="small muted">After saving, the case goes back to "Needs review (rewritten)" and only runs by default after you click "Approve" again. The dataset, preset state and required capabilities cannot be changed here. Editing a non-English turn drops its English gloss.</p>
    <label>Title<input value={title} required maxLength={200} onChange={event=>setTitle(event.target.value)}/></label>
    <label>What it checks<textarea value={summary} required onChange={event=>setSummary(event.target.value)}/></label>
    {turns.map((text,index)=><label key={index}>Turn {index+1} user input
      <textarea value={text} required maxLength={4000} onChange={event=>setTurns(old=>old.map((row,i)=>i===index?event.target.value:row))}/>
      {turns.length>1&&<button type="button" className="text-link" onClick={()=>setTurns(old=>old.filter((_,i)=>i!==index))}>Remove this turn</button>}</label>)}
    {turns.length<8&&<button type="button" className="text-link" onClick={()=>setTurns(old=>[...old,''])}>Add a turn</button>}
    <label>Judge context (judge model only)<textarea value={context} onChange={event=>setContext(event.target.value)}/></label>
    <fieldset><legend>Checks</legend>
      {checks.map((check,index)=><div key={index} className="case-check">
        <input aria-label="Check ID" value={check.id} required onChange={event=>patch(index,{id:event.target.value})}/>
        {check.type==='judge'?<>
          <select aria-label="Judge mode" value={check.mode} onChange={event=>patch(index,{mode:event.target.value as DraftCheck['mode']})}>
            <option value="must">Must</option><option value="must_not">Must not</option></select>
          <textarea aria-label="Judge criterion" value={check.text} required onChange={event=>patch(index,{text:event.target.value})}/></>
          :<><code>{check.type}</code><textarea aria-label="Deterministic check parameters (JSON)" value={check.json} onChange={event=>patch(index,{json:event.target.value})}/></>}
        <button type="button" className="text-link" onClick={()=>setChecks(old=>old.filter((_,i)=>i!==index))}>Remove</button>
      </div>)}
      <button type="button" className="text-link" onClick={()=>setChecks(old=>[...old,{id:`check_${old.length+1}`,type:'judge',mode:'must',text:'',json:''}])}>Add a model-judged check</button>
    </fieldset>
    <label>Review notes<textarea value={notes} onChange={event=>setNotes(event.target.value)}/></label>
    <div className="admin-actions"><button className="button primary" disabled={busy}>Save changes</button>
      <button type="button" className="button secondary" disabled={busy} onClick={()=>setEditing(false)}>Cancel</button></div>
  </form>;
}
type Catalog={development:Case[];offline:Suite[];live:Suite[];review_dimensions:string[];benchmark_statuses?:Record<string,number>};
export type BenchmarkCase={id:string;title:string;status:string;category:string;runs:number;passed_runs:number;pass_rate:number|null;
  ci95:[number,number]|null;flaky:boolean;execution_errors:number;judge_incomplete:boolean;mean_tokens:number|null;
  mean_cost_usd:number|null;mean_latency_ms:number|null;checks:Record<string,{pass_rate:number|null;type:string}>};
export type BenchmarkSummary={overall:Record<string,number|null>;config:{repeats:number;model?:string;judge_model?:string|null};
  versions:Record<string,string|null>;skipped:{id:string;missing:string[]}[];cases:BenchmarkCase[]};
export type Run={id:string;mode:string;suite:string;status:string;created_at:string;elapsed_ms?:number;repeats?:number;statuses?:string[];
  test_count?:number|null;error?:string;report?:{execution_status:string;checks:Record<string,boolean>};benchmark?:BenchmarkSummary};
const states:Record<string,string>={running:'Running',passed:'Passed',failed:'Failed',interrupted:'Interrupted',imported:'Imported',completed:'Completed'};
const statusLabels:Record<string,string>={approved:'Approved',needs_review:'Needs review (rewritten)',draft:'Needs review (new)',deferred:'Deferred (later stage)'};
const pct=(value:number|null|undefined)=>value==null?'—':`${Math.round(value*1000)/10}%`;

function checkText(check:Check) {
  if(check.type==='judge')return check.must?`Must: ${check.must}`:`Must not: ${check.must_not}`;
  const {id:_id,type,...rest}=check;
  return `${type} ${JSON.stringify(rest)}`;
}

type Baseline={id:string;label:string;summary:BenchmarkSummary};
const signed=(value:number)=>`${value>0?'+':''}${Math.round(value*1000)/10} pp`;

// Before/after on the cases both runs share; cases missing from either side are listed, not counted.
export function BaselineComparison({summary,baselines}:{summary:BenchmarkSummary;baselines:Baseline[]}) {
  const [key,setKey]=useState('');
  const base=baselines.find(item=>item.id===key);
  const old=new Map((base?.summary.cases??[]).map(row=>[row.id,row]));
  const shared=summary.cases.filter(row=>old.has(row.id)&&row.pass_rate!=null&&old.get(row.id)!.pass_rate!=null);
  const runsOf=(rows:BenchmarkCase[])=>rows.reduce((a,row)=>({runs:a.runs+row.runs,passed:a.passed+row.passed_runs}),{runs:0,passed:0});
  const now=runsOf(shared), before=runsOf(shared.map(row=>old.get(row.id)!));
  const rate=(t:{runs:number;passed:number})=>t.runs?t.passed/t.runs:null;
  const changed=shared.filter(row=>row.pass_rate!==old.get(row.id)!.pass_rate);
  return <div className="bench-compare">
    <label>Baseline<select value={key} onChange={event=>setKey(event.target.value)}>
      <option value="">Choose an earlier run</option>
      {baselines.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
    {base&&<>
      <div className="task-facts">
        <span>{shared.length} shared cases</span>
        <span>Run pass rate {pct(rate(before))} → <strong>{pct(rate(now))}</strong>
          {rate(before)!=null&&rate(now)!=null&&` (${signed(rate(now)!-rate(before)!)})`}</span>
        <span>{changed.length} cases changed</span>
      </div>
      {!!changed.length&&<div className="table-scroll"><table><thead><tr><th>Case</th><th>Before</th><th>Now</th><th>Change</th></tr></thead>
        <tbody>{changed.map(row=>{const prev=old.get(row.id)!;return <tr key={row.id}>
          <td><strong>{row.id}</strong> {row.title}</td><td>{prev.passed_runs}/{prev.runs}</td><td>{row.passed_runs}/{row.runs}</td>
          <td><span className={`pill ${row.pass_rate!>prev.pass_rate!?'ok':'danger'}`}>{signed(row.pass_rate!-prev.pass_rate!)}</span></td></tr>;})}</tbody></table></div>}
      <p className="small muted">Only cases run in both runs are compared. Prompt version: {base.summary.versions.prompt_manifest??'—'} → {summary.versions.prompt_manifest??'—'};
        model {base.summary.config.model??'—'} → {summary.config.model??'—'}. With few repeats per case results vary a lot; read them together with the 95% intervals.</p>
    </>}
  </div>;
}

export function BenchmarkResult({summary,runId,baselines=[]}:{summary:BenchmarkSummary;runId:string;baselines?:Baseline[]}) {
  const [open,setOpen]=useState<string|null>(null);
  return <div className="bench-result">
    <div className="task-facts">
      <span>Mean case pass rate <strong>{pct(summary.overall.mean_case_pass_rate)}</strong></span>
      <span>Stable pass {summary.overall.stable_pass_cases??'—'} / stable fail {summary.overall.stable_fail_cases??'—'} / flaky {summary.overall.flaky_cases??'—'}</span>
      <span>{summary.config.repeats} repeats per case</span>
      <span>Known cost {summary.overall.known_cost_usd==null?'unknown':`USD ${summary.overall.known_cost_usd.toFixed(4)}`}</span>
      {summary.config.model&&<span>Model <code>{summary.config.model}</code></span>}
      {summary.config.judge_model&&<span>Judge <code>{summary.config.judge_model}</code></span>}
    </div>
    <div className="table-scroll"><table><thead><tr><th>Case</th><th>Pass rate</th><th>95% interval</th><th>Runs</th><th>Status</th><th>Mean tokens</th><th></th></tr></thead>
      <tbody>{summary.cases.map(row=><Fragment key={row.id}>
        <tr><td><strong>{row.id}</strong> {row.title}</td><td><Meter value={row.pass_rate} tone={row.pass_rate!=null&&row.pass_rate<1?'bad':'accent'}/></td>
          <td>{row.ci95?`${pct(row.ci95[0])}–${pct(row.ci95[1])}`:'—'}</td><td>{row.passed_runs}/{row.runs}</td>
          <td>{row.flaky&&<span className="pill amber">Flaky</span>} {row.execution_errors>0&&<span className="pill danger">Execution errors {row.execution_errors}</span>} {row.judge_incomplete&&<span className="pill neutral">Judging incomplete</span>}</td>
          <td>{row.mean_tokens==null?'unknown':Math.round(row.mean_tokens).toLocaleString()}</td>
          <td><button className="text-link" onClick={()=>setOpen(open===row.id?null:row.id)}>{open===row.id?'Hide':'Checks'}</button></td></tr>
        {open===row.id&&<tr><td colSpan={7}><ul className="check-list">{Object.entries(row.checks).map(([id,value])=>
          <li key={id}><code>{id}</code> <span className="muted">{value.type==='judge'?'model-judged':'deterministic'}</span> <Meter value={value.pass_rate} tone={value.pass_rate!=null&&value.pass_rate<1?'bad':'accent'}/></li>)}</ul></td></tr>}
      </Fragment>)}</tbody></table></div>
    {!!baselines.length&&<BaselineComparison summary={summary} baselines={baselines}/>}
    {!!summary.skipped.length&&<p className="small muted">Skipped (capability not implemented): {summary.skipped.map(row=>`${row.id} (${row.missing.join(', ')})`).join('; ')}</p>}
    <a className="text-link" href={`/api/v1/admin/evals/runs/${runId}/report`} target="_blank" rel="noreferrer">Open the full report JSON (with every run's conversation)</a>
  </div>;
}

export default function Evaluations({onError}:{onError:(error:unknown)=>void}) {
  const [catalog,setCatalog]=useState<Catalog|null>(null);
  const [runs,setRuns]=useState<Run[]>([]);
  const [confirmation,setConfirmation]=useState(false);
  const [submitting,setSubmitting]=useState(false);
  const [file,setFile]=useState<File|null>(null);
  const [repeats,setRepeats]=useState(3);
  const [statuses,setStatuses]=useState<string[]>(['approved']);
  const [filter,setFilter]=useState('all');
  const running=runs.some(row=>row.status==='running');

  async function refresh(){setRuns(await adminApi<Run[]>('/evals/runs'));}
  useEffect(()=>{
    void adminApi<Catalog>('/evals/catalog').then(setCatalog).catch(onError);
    void refresh().catch(onError);
  },[]);
  useEffect(()=>{
    if(!running)return;
    const timer=window.setInterval(()=>void refresh().catch(onError),3000);
    return ()=>window.clearInterval(timer);
  },[running]);

  async function start(suite:string,mode:'offline'|'live',extra:Record<string,unknown>={}){
    setSubmitting(true);
    try {
      const row=await adminApi<Run>('/evals/runs',{suite,mode,confirmed:mode==='live'&&confirmation,...extra});
      setRuns(old=>[row,...old]);
      setConfirmation(false);
    } catch(error){onError(error);}
    finally{setSubmitting(false);}
  }
  async function importRun(event:React.FormEvent) {
    event.preventDefault();
    if(!file)return;
    setSubmitting(true);
    try{await adminApi('/evals/import',JSON.parse(await file.text()));await refresh();}
    catch(error){onError(error);}
    finally{setSubmitting(false);}
  }
  const selectedCases=(catalog?.development??[]).filter(item=>statuses.includes(item.status??'approved'));
  const shownCases=(catalog?.development??[]).filter(item=>filter==='all'||item.status===filter);

  return <>
    <section className="panel admin-card"><h2>Benchmark</h2>
      <p className="small muted">Each case runs through the real API in its own temporary project. Checks are either deterministic (recorded by the host) or model-judged; grading material is never sent to the model under test. This incurs model costs.</p>
      <div className="bench-controls">
        <fieldset><legend>Cases to run</legend>
          {(['approved','needs_review','draft'] as const).map(status=><label key={status} className="check"><input type="checkbox" checked={statuses.includes(status)}
            onChange={event=>setStatuses(old=>event.target.checked?[...old,status]:old.filter(item=>item!==status))}/>{statusLabels[status]} ({catalog?.benchmark_statuses?.[status]??0})</label>)}
        </fieldset>
        <label>Repeats per case<select value={repeats} onChange={event=>setRepeats(Number(event.target.value))}>{[1,2,3,4,5].map(n=><option key={n} value={n}>{n}</option>)}</select></label>
        <div className="small muted">Will run {selectedCases.length} cases × {repeats} (cases needing unimplemented capabilities are skipped automatically)</div>
      </div>
      <label className="check"><input type="checkbox" checked={confirmation} onChange={event=>setConfirmation(event.target.checked)}/>Confirm real model calls for this run</label>
      <div className="admin-actions"><button className="button primary" disabled={!confirmation||running||submitting||!statuses.length}
        onClick={()=>void start('benchmark','live',{repeats,statuses})}>Run Benchmark</button></div>
    </section>

    <SearchSamples onError={onError}/>
    <BrowserSuites onError={onError}/>
    <Skills onError={onError}/>

    <section className="panel admin-card"><h2>Other evaluations</h2>
      <h3>Offline regressions</h3>
      <div className="admin-actions">{catalog?.offline.map(suite=><button key={suite.id} className="button secondary"
        disabled={running||submitting} onClick={()=>void start(suite.id,'offline')}>Run {suite.label}</button>)}</div>
      <h3>Single real-model acceptance checks</h3>
      <div className="admin-actions">{catalog?.live.map(suite=><button key={suite.id} className="button secondary"
        disabled={!confirmation||running||submitting} onClick={()=>void start(suite.id,'live')}>{suite.label}</button>)}</div>
      <form onSubmit={importRun}><label>Import an existing advisor acceptance JSON<input type="file" accept=".json,application/json" onChange={event=>setFile(event.target.files?.[0]??null)}/></label>
        <button className="button secondary" disabled={!file||submitting}>Import past result</button></form>
    </section>

    <section className="panel admin-card"><h2>Run history</h2>
      {!runs.length&&<p>No evaluation runs yet.</p>}
      {runs.map(run=><article key={run.id} className="admin-task">
        <strong>{run.suite}</strong> · {run.mode==='offline'?'offline':run.mode==='live'?'real model':run.mode==='cli'?'real model (command line)':'imported'} · {states[run.status]??run.status}
        {run.test_count!=null&&` · ${run.test_count} tests`}{run.elapsed_ms!=null&&` · ${(run.elapsed_ms/1000).toFixed(1)} s`} · {new Date(run.created_at).toLocaleString()}
        {run.error&&<p>{run.error}</p>}
        {run.benchmark&&<BenchmarkResult summary={run.benchmark} runId={run.id}
          baselines={runs.filter(other=>other.benchmark&&other.created_at<run.created_at).map(other=>({id:other.id,summary:other.benchmark!,
            label:`${new Date(other.created_at).toLocaleString()} · ${other.benchmark!.cases.length} cases × ${other.benchmark!.config.repeats} · mean ${pct(other.benchmark!.overall.mean_case_pass_rate)}`}))}/>}
        {run.report&&<details><summary>Show execution status and checks</summary><p>Execution status: {run.report.execution_status}</p>
          {!Object.keys(run.report.checks).length&&<p>This report has no separate checks.</p>}
          <ul>{Object.entries(run.report.checks).map(([key,value])=><li key={key}>{key} · {value?'passed':'failed'}</li>)}</ul>
        </details>}
      </article>)}
    </section>

    <section className="panel admin-card"><h2>Development cases</h2>
      <div className="monitor-toolbar"><div className="segmented" role="group" aria-label="Case status">{[['all','All'],['approved','Approved'],['needs_review','Needs review (rewritten)'],['draft','Needs review (new)'],['deferred','Deferred']].map(([key,label])=>
        <button key={key} type="button" className={filter===key?'active':''} onClick={()=>setFilter(key)}>{label}</button>)}</div></div>
      {shownCases.map(item=><details key={item.id} className="admin-task benchmark-case">
        <summary><strong>{item.id}</strong> · {item.description} {item.status&&<span className={`pill ${item.status==='approved'?'ok':'amber'}`}>{statusLabels[item.status]??item.status}</span>}
          {!!item.capabilities?.length&&<span className="pill neutral">Requires: {item.capabilities.join(', ')}</span>}</summary>
        {item.summary&&<p><strong>What it checks: </strong>{item.summary}</p>}
        <p className="small muted">Data: {item.market}</p>
        <strong>User input</strong><pre>{Array.isArray(item.input)?item.input.map((text,index)=>`Turn ${index+1}: ${text}`).join('\n'):String(item.input??'')}</pre>
        {!!item.rubric?.length&&<><strong>Checks</strong><ul className="check-list">{item.rubric.map(check=><li key={check.id}><code>{check.id}</code> {checkText(check)}</li>)}</ul></>}
        {item.review_notes&&<p className="notice warm">{item.review_notes}</p>}
        <CaseReview key={item.revision} item={item} onError={onError}
          onDone={async()=>setCatalog(await adminApi<Catalog>('/evals/catalog'))}/>
      </details>)}
    </section>
    <ReviewPanel onError={onError}/>
  </>;
}
