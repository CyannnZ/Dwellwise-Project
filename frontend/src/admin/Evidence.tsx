import {useEffect,useState} from 'react';
import {adminApi} from './api';

type Lead={url:string;domain:string;title:string;listed_rent:number|null;net_effective_rent?:number|null;concession?:{text:string;seen_at:string}|null;bedrooms:number|null;bathrooms:number|null;unit_kind:string;
  address_text:string|null;availability_evidence:string|null;fees_mentioned:string|null;photo_count:number;source_type:string;
  risk_level:string;risk_notes:string[];link_status:string;availability_basis?:string;unit_label?:string|null;fit:{group:string;hard_unknown:Record<string,string|null>;hard_near:string[]}|null};
type SearchRun={scenario:string;label:string;area_id:string;execution_status:string;error_code:string|null;elapsed_seconds:number;
  status?:string;search_calls?:number;sources_consulted?:number;leads_kept?:number;dropped?:Record<string,number>;fit_status?:string;
  fit_summary?:Record<string,number>;risk_levels?:Record<string,number>;source_types?:Record<string,number>;link_status?:Record<string,number>;
  domains?:string[];field_completeness?:Record<string,number>;estimated_cost_usd?:number|null;cost_basis?:string;input_tokens?:number|null;
  output_tokens?:number|null;provider_actions?:Record<string,number>|null;
  page_reader?:Record<string,unknown>|null;verified_by?:Record<string,number>;leads?:Lead[];comparison?:{execution_status:string;reason?:string;compared?:number};
  skill?:string|null};
type Rating={rating:string;reason:string;rated_at:string;rater?:string};
type Sample={id:string;created_at:string;model:string;price_version:string|null;search_scope:string;max_calls_per_turn:number;runs:SearchRun[];
  reasoning_effort?:string|null;stage?:{code:string;label:string};ratings:Record<string,Rating>};
type Suite={id:string;label:string;note:string|null;report:string;available:boolean;started_at?:string;duration_ms?:number;passed?:number;
  failed?:number;flaky?:number;skipped?:number;tests?:{title:string;file:string;status:string;duration_ms:number;retries:number;error:string|null}[]};

const groupNames:Record<string,string>={recommended:'Meets hard conditions',near_budget:'Slightly over budget',needs_check:'Needs checking'};
const ratingNames:Record<string,string>={good:'Good',ok:'OK',poor:'Poor'};
const tierNames:Record<string,string>={static:'page source',rendered:'browser render',provider:'opened by search'};
const unreadNames:Record<string,string>={no_match:'unit not found on the page',blocked:'site blocked access',robots_disallowed:'disallowed by robots',unsafe:'non-public address',
  error:'request failed',not_available:'no local browser',skipped:'render not attempted',dead:'page does not exist',moved_away:'redirected after removal'};
const basisNames:Record<string,string>={explicit:'page says available',listed_by_publisher:'in the publisher\'s availability list',unstated_private:'not stated by the landlord; confirm'};
const dropNames:Record<string,string>={original_page_not_opened:'unit page not opened',original_page_opened_with_other_query:'same page opened with other parameters',unit_not_identified:'unit not recognised in the availability list',availability_unconfirmed:'page does not say available',unavailable_or_conflicting:'removed or conflicting information',
  not_a_listing_page:'not a single-listing page',url_not_in_provider_sources:'link not among search sources',blocked_domain:'blocked site',duplicate_url:'duplicate link',
  over_limit:'over the count limit',hard_condition_failed:'fails a hard condition',page_not_found:'page does not exist',listing_removed_redirect:'redirected after removal',invalid_url:'invalid link',invalid_row:'invalid format'};
const pairs=(value?:Record<string,number>|null,names:Record<string,string>={})=>value&&Object.keys(value).length
  ?Object.entries(value).map(([key,count])=>`${names[key]??key} ${count}`).join(' · '):'—';
const pct=(value:number)=>`${Math.round(value*100)}%`;
const raterNames:Record<string,string>={admin:'Human rating',assistant_rubric:'Rubric score (Claude, fixed criteria, awaiting human review)'};
const rubricText='Good: at least 2 listings meet every hard condition (comparable) and none is high-risk; OK: only 1 meets them, or 2+ but with a high risk; Poor: the search failed or no listing meets the hard conditions.';

function stageOf(sample:Sample){
  if(sample.stage)return sample.stage;
  const skill=sample.runs.map(run=>run.skill?.split(':')[0]).find(Boolean)??'no skill';
  const label=`${skill} · budget ${sample.max_calls_per_turn} · reasoning ${sample.reasoning_effort??'default'}`;
  return {code:label,label};
}

/** One row per change stage, oldest first: how each round of fixes changed the outcome. */
function StageSummary({samples}:{samples:Sample[]}) {
  const groups=new Map<string,{label:string;first:string;samples:Sample[]}>();
  for(const sample of samples){const stage=stageOf(sample);const group=groups.get(stage.code)??{label:stage.label,first:sample.created_at,samples:[]};
    group.samples.push(sample);if(sample.created_at<group.first)group.first=sample.created_at;groups.set(stage.code,group);}
  const rows=[...groups.entries()].sort((a,b)=>a[1].first.localeCompare(b[1].first)).map(([code,group])=>{
    const runs=group.samples.flatMap(sample=>sample.runs.map(run=>({run,rating:sample.ratings[run.scenario]})));
    const done=runs.filter(item=>item.run.execution_status==='success');
    const mean=(values:number[])=>values.length?values.reduce((a,b)=>a+b,0)/values.length:null;
    const ratings=runs.reduce<Record<string,number>>((acc,item)=>{if(item.rating)acc[item.rating.rating]=(acc[item.rating.rating]??0)+1;return acc;},{});
    return {code,label:group.label,count:runs.length,success:done.length,
      kept:mean(done.map(item=>item.run.leads_kept??0)),comparable:runs.length?runs.filter(item=>(item.run.fit_summary?.recommended??0)>=2).length/runs.length:null,
      seconds:mean(done.map(item=>item.run.elapsed_seconds)),cost:mean(done.map(item=>item.run.estimated_cost_usd??0)),ratings,rated:runs.filter(item=>item.rating).length};
  });
  if(!rows.length)return null;
  return <div className="table-scroll"><table><thead><tr><th>Stage</th><th>Searches</th><th>Succeeded</th><th>Mean kept</th><th>Comparable rate (≥2 meet hard conditions)</th>
    <th>Mean time</th><th>Mean cost</th><th>Ratings good / OK / poor</th></tr></thead>
    <tbody>{rows.map(row=><tr key={row.code}><td><strong>{row.code.length<=4?row.code:''}</strong> {row.label}</td><td>{row.count}</td>
      <td>{row.success}/{row.count}</td><td>{row.kept==null?'—':row.kept.toFixed(1)}</td><td>{row.comparable==null?'—':pct(row.comparable)}</td>
      <td>{row.seconds==null?'—':`${row.seconds.toFixed(0)} s`}</td><td>{row.cost==null?'—':`USD ${row.cost.toFixed(3)}`}</td>
      <td>{row.ratings.good??0} / {row.ratings.ok??0} / {row.ratings.poor??0}{row.rated<row.count&&<span className="small muted"> ({row.count-row.rated} unrated)</span>}</td></tr>)}</tbody></table></div>;
}

function RunView({sample,run,onRated,onError}:{sample:Sample;run:SearchRun;onRated:()=>Promise<void>;onError:(error:unknown)=>void}) {
  const rated=sample.ratings[run.scenario];
  const [busy,setBusy]=useState(false);
  async function rate(event:React.FormEvent<HTMLFormElement>){
    event.preventDefault();const form=new FormData(event.currentTarget);setBusy(true);
    try{await adminApi(`/evals/search-samples/${sample.id}/rating`,{scenario:run.scenario,rating:form.get('rating'),reason:form.get('reason')});await onRated();}
    catch(error){onError(error);}finally{setBusy(false);}
  }
  return <article className="admin-task sample-run">
    <strong>{run.label}</strong>
    {run.execution_status!=='success'?<p className="notice warm">Run failed: {run.error_code} ({run.elapsed_seconds} s)</p>:<>
      <div className="task-facts">
        <span>Kept <strong>{run.leads_kept}</strong></span><span>Groups {pairs(run.fit_summary,groupNames)}</span>
        <span>Time {run.elapsed_seconds} s</span>
        <span>Cost {run.estimated_cost_usd==null?'unknown':`USD ${run.estimated_cost_usd.toFixed(3)}`}{run.cost_basis&&` (${run.cost_basis})`}</span>
        <span>Token {run.input_tokens??'—'} / {run.output_tokens??'—'}</span>
      </div>
      <div className="task-facts small">
        <span>Search budget use {pairs(run.provider_actions)} (limit {sample.max_calls_per_turn} per turn)</span>
        <span>Sources consulted {run.sources_consulted}</span><span>Dropped {pairs(run.dropped,dropNames)}</span>
      </div>
      {run.page_reader&&<div className="task-facts small">
        <span>Host read {String(run.page_reader.host_attempted??0)} pages</span>
        <span>Read (by level) {pairs(run.page_reader.host_matched_by_tier as Record<string,number>,tierNames)}</span>
        <span>Not read {pairs(run.page_reader.host_unread as Record<string,number>,unreadNames)}</span>
        <span>Kept listings verified by {pairs(run.verified_by,tierNames)}</span>
      </div>}
      {!!run.leads_kept&&<div className="task-facts small">
        <span>Risk {pairs(run.risk_levels)}</span><span>Source types {pairs(run.source_types)}</span><span>Links {pairs(run.link_status)}</span>
        <span>Field completeness {run.field_completeness?Object.entries(run.field_completeness).map(([key,value])=>`${key} ${pct(value)}`).join(' · '):'—'}</span>
        <span>Comparison {run.comparison?.execution_status}{run.comparison?.reason&&` (${run.comparison.reason})`}</span>
      </div>}
      {!!run.leads?.length&&<div className="table-scroll"><table><thead><tr><th>Listing</th><th>Rent</th><th>Layout</th><th>Group / to check</th><th>Risk</th></tr></thead>
        <tbody>{run.leads.map(lead=><tr key={lead.url}>
          <td><a className="text-link" href={lead.url} target="_blank" rel="noreferrer">{lead.title}</a><br/><span className="small muted">{lead.domain} · {lead.address_text??'address not stated'}{lead.unit_label&&` · #${lead.unit_label}`} · {basisNames[lead.availability_basis??'explicit']??lead.availability_basis}</span></td>
          <td>{lead.listed_rent!=null?`$${lead.listed_rent.toLocaleString()}`:lead.net_effective_rent!=null?`net effective $${lead.net_effective_rent.toLocaleString()}`:'not stated'}{lead.concession?.text&&<><br/><span className="small muted">Offer: {lead.concession.text}</span></>}</td>
          <td>{lead.unit_kind==='room'?'Room':lead.bedrooms==null?'not stated':lead.bedrooms===0?'Studio':`${lead.bedrooms} bed`}</td>
          <td>{lead.fit?groupNames[lead.fit.group]??lead.fit.group:'Not grouped'}{lead.fit&&Object.keys(lead.fit.hard_unknown).length>0&&<span className="small muted"> · {Object.keys(lead.fit.hard_unknown).join(', ')}</span>}</td>
          <td>{lead.risk_level}{lead.risk_notes.length>0&&<span className="small muted"> · {lead.risk_notes.join('; ')}</span>}</td></tr>)}</tbody></table></div>}
    </>}
    {rated&&<p className="small">{raterNames[rated.rater??'admin']??rated.rater}: <strong>{ratingNames[rated.rating]??rated.rating}</strong> · {rated.reason}</p>}
    {(!rated||rated.rater==='assistant_rubric')&&<form className="ab-form" onSubmit={rate}>
        <fieldset className="ab-choice"><legend>{rated?'Review: your rating replaces the rubric score':'How was this result?'}</legend>
          {Object.entries(ratingNames).map(([value,label])=><label key={value} className="check"><input type="radio" name="rating" value={value} required/>{label}</label>)}</fieldset>
        <label>Reason<textarea name="reason" required maxLength={4000}/></label>
        <button className="button secondary" disabled={busy}>Save rating</button>
      </form>}
  </article>;
}

export function SearchSamples({onError}:{onError:(error:unknown)=>void}) {
  const [samples,setSamples]=useState<Sample[]|null>(null);
  async function refresh(){setSamples(await adminApi<Sample[]>('/evals/search-samples'));}
  useEffect(()=>{void refresh().catch(onError);},[]);
  return <section className="panel admin-card"><h2>Web search samples</h2>
    <p className="small muted">Generated by <code>scripts/check_web_search_live.py --live</code>; uses the real search path and counts against the local quota. Scenario conditions are synthetic; listings are public page observations, not publisher-confirmed availability.</p>
    {samples&&!samples.length&&<p>No samples yet.</p>}
    {!!samples?.length&&<><h3>Summary by change stage</h3>
      <p className="small muted">Search results vary a lot between runs, so one run says little; look at the average over several runs in the same stage. Rubric: {rubricText}</p>
      <StageSummary samples={samples}/></>}
    {samples?.map(sample=><details key={sample.id} className="admin-task" open={sample===samples[0]}>
      <summary><strong>{new Date(sample.created_at).toLocaleString()}</strong> · {stageOf(sample).label} · model <code>{sample.model}</code> · {sample.runs.length} scenarios ·
        kept {sample.runs.reduce((total,run)=>total+(run.leads_kept??0),0)} · cost USD {sample.runs.reduce((total,run)=>total+(run.estimated_cost_usd??0),0).toFixed(3)}</summary>
      {sample.runs.map(run=><RunView key={run.scenario} sample={sample} run={run} onRated={refresh} onError={onError}/>)}
    </details>)}
  </section>;
}

type Skill={id:string;version:string;kind:string;file:string;used_by:string;approved:boolean;approved_by?:string;approved_at?:string;
  approval_basis?:string;boundaries?:string;sha256:string|null;text:string|null};
export function Skills({onError}:{onError:(error:unknown)=>void}) {
  const [skills,setSkills]=useState<Skill[]|null>(null);
  useEffect(()=>{void adminApi<Skill[]>('/evals/skills').then(setSkills).catch(onError);},[]);
  return <section className="panel admin-card"><h2>Skills</h2>
    <p className="small muted">Developer-approved skill library; files are in <code>backend/app/skills/</code> and registered in <code>manifest.json</code>. Read-only here; adding or changing a skill needs developer approval and a file change.</p>
    {skills?.map(skill=><details key={skill.id} className="admin-task">
      <summary><strong>{skill.id}</strong> v{skill.version} · {skill.kind==='host_procedure'?'Fixed host procedure (run by code)':'Model instructions'} ·
        <span className={`pill ${skill.approved?'ok':'danger'}`}>{skill.approved?`Approved ${skill.approved_at}`:'Not approved; will not load'}</span>
        {skill.sha256&&<span className="muted"> · {skill.sha256}</span>}</summary>
      <p className="small"><strong>Used by: </strong>{skill.used_by}</p>
      {skill.approval_basis&&<p className="small"><strong>Approval basis: </strong>{skill.approval_basis}</p>}
      {skill.boundaries&&<p className="small"><strong>Boundaries: </strong>{skill.boundaries}</p>}
      <pre className="skill-text">{skill.text??'File missing'}</pre>
    </details>)}
  </section>;
}

export function BrowserSuites({onError}:{onError:(error:unknown)=>void}) {
  const [suites,setSuites]=useState<Suite[]|null>(null);
  useEffect(()=>{void adminApi<Suite[]>('/evals/browser-suites').then(setSuites).catch(onError);},[]);
  return <section className="panel admin-card"><h2>Browser end-to-end</h2>
    <p className="small muted">Reads the latest Playwright JSON report (under <code>runs/</code>). Run <code>npx playwright test --config &lt;config&gt;</code> in the frontend directory, then refresh.</p>
    {suites?.map(suite=><details key={suite.id} className="admin-task">
      <summary><strong>{suite.label}</strong> · {!suite.available?'No report':<>
        <span className={`pill ${suite.failed?'danger':'ok'}`}>passed {suite.passed} · failed {suite.failed}{suite.flaky?` · flaky ${suite.flaky}`:''}</span>
        {' '}{suite.duration_ms!=null&&`${(suite.duration_ms/1000).toFixed(1)} s`} · {suite.started_at&&new Date(suite.started_at).toLocaleString()}</>}
        {suite.note&&<span className="pill amber">{suite.note}</span>}</summary>
      <p className="small muted"><code>runs/{suite.report}</code></p>
      {!!suite.tests?.length&&<ul className="check-list">{suite.tests.map(test=><li key={test.file+test.title}>
        <span className={`pill ${test.status==='passed'?'ok':'danger'}`}>{test.status}</span> {test.title}
        <span className="muted">{(test.duration_ms/1000).toFixed(1)} s{test.retries?` · retries ${test.retries}`:''}</span>
        {test.error&&<span className="small muted">— {test.error}</span>}</li>)}</ul>}
    </details>)}
  </section>;
}
