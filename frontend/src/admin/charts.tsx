import {useState} from 'react';

export type Day={date:string;tasks:number;failed:number;model_calls:number;tokens:number|null;known_cost:number|null};
const OK='#3346c9', BAD='#d9822b';

/** Daily tasks, stacked: finished vs not finished. Hover shows exact counts; a table view follows. */
export function DailyChart({days}:{days:Day[]}) {
  const [hover,setHover]=useState<number|null>(null);
  if(!days.length)return <p className="muted">No daily data yet.</p>;
  const width=640, height=180, pad={l:32,r:8,t:10,b:24};
  const max=Math.max(1,...days.map(d=>d.tasks));
  const step=(width-pad.l-pad.r)/days.length, bar=Math.max(4,Math.min(28,step-6));
  const y=(v:number)=>pad.t+(height-pad.t-pad.b)*(1-v/max);
  const ticks=[0,Math.ceil(max/2),max].filter((v,i,a)=>a.indexOf(v)===i);
  const active=hover==null?null:days[hover];
  return <div className="chart">
    <div className="chart-legend"><span><i style={{background:OK}}/>Completed and other</span><span><i style={{background:BAD}}/>Unfinished (failed / interrupted / unavailable)</span></div>
    <div className="chart-frame">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Tasks per day">
        {ticks.map(t=><g key={t}><line x1={pad.l} x2={width-pad.r} y1={y(t)} y2={y(t)} className="grid"/><text x={pad.l-6} y={y(t)+4} textAnchor="end" className="axis">{t}</text></g>)}
        {days.map((d,i)=>{const x=pad.l+i*step+(step-bar)/2;const ok=d.tasks-d.failed;
          return <g key={d.date} onMouseEnter={()=>setHover(i)} onMouseLeave={()=>setHover(null)}>
            <rect x={pad.l+i*step} y={pad.t} width={step} height={height-pad.t-pad.b} fill="transparent"/>
            {ok>0&&<rect x={x} y={y(d.tasks)+(d.failed?2:0)} width={bar} height={Math.max(0,y(d.failed)-y(d.tasks)-(d.failed?2:0))} rx={3} fill={OK} opacity={hover==null||hover===i?1:.45}/>}
            {d.failed>0&&<rect x={x} y={y(d.failed)} width={bar} height={y(0)-y(d.failed)} rx={3} fill={BAD} opacity={hover==null||hover===i?1:.45}/>}
            {(days.length<=8||i%Math.ceil(days.length/7)===0)&&<text x={x+bar/2} y={height-6} textAnchor="middle" className="axis">{d.date.slice(5)}</text>}
          </g>;})}
      </svg>
      {active&&<div className="chart-tip" style={{left:`${((pad.l+(hover!+.5)*step)/width)*100}%`}}>
        <strong>{active.date}</strong><span>Tasks {active.tasks}</span><span>Unfinished {active.failed}</span><span>Model calls {active.model_calls}</span>
        <span>Tokens {active.tokens==null?'unknown':active.tokens.toLocaleString()}</span><span>Known cost {active.known_cost==null?'unknown':`USD ${active.known_cost.toFixed(4)}`}</span></div>}
    </div>
    <details className="chart-table"><summary>View as a table</summary><div className="table-scroll"><table><thead><tr><th>Date</th><th>Tasks</th><th>Unfinished</th><th>Model calls</th><th>Tokens</th><th>Known cost</th></tr></thead>
      <tbody>{days.map(d=><tr key={d.date}><td>{d.date}</td><td>{d.tasks}</td><td>{d.failed}</td><td>{d.model_calls}</td><td>{d.tokens==null?'unknown':d.tokens.toLocaleString()}</td><td>{d.known_cost==null?'unknown':d.known_cost.toFixed(4)}</td></tr>)}</tbody></table></div></details>
  </div>;
}

/** Horizontal proportion bar; text carries the value, the bar only reinforces it. */
export function Meter({value,tone='accent'}:{value:number|null;tone?:'accent'|'bad'}) {
  if(value==null)return <span className="muted">—</span>;
  return <span className="meter"><span className="meter-track"><span className={`meter-fill ${tone}`} style={{width:`${Math.min(100,Math.max(value*100,value>0?3:0))}%`}}/></span><span>{(value*100).toFixed(1)}%</span></span>;
}

/** Span waterfall for one run: offsets from timestamps, widths from elapsed time. */
export function Waterfall({spans}:{spans:{kind:string;operation:string;status:string;elapsed_ms:number;timestamp?:string|null;error_code:string|null}[]}) {
  const rows=spans.filter(span=>span.kind!=='task'&&span.timestamp);
  const task=spans.find(span=>span.kind==='task');
  if(!rows.length)return null;
  const ends=rows.map(span=>Date.parse(span.timestamp!));
  const starts=rows.map((span,i)=>ends[i]-span.elapsed_ms);
  const origin=Math.min(...starts);
  const total=Math.max(task?.elapsed_ms??0,Math.max(...ends)-origin,1);
  return <div className="waterfall" aria-label="Run timeline">
    {rows.map((span,i)=><div key={i} className="waterfall-row" title={`${span.operation} · ${(span.elapsed_ms/1000).toFixed(2)} s${span.error_code?` · ${span.error_code}`:''}`}>
      <span className="waterfall-label">{span.kind==='model'?'Model':'Tool'} · {span.operation}</span>
      <span className="waterfall-track"><span className={`waterfall-bar ${span.kind} ${span.status!=='success'?'error':''}`}
        style={{left:`${((starts[i]-origin)/total)*100}%`,width:`${Math.max(.8,(span.elapsed_ms/total)*100)}%`}}/></span>
      <span className="waterfall-time">{(span.elapsed_ms/1000).toFixed(2)}s</span>
    </div>)}
  </div>;
}
