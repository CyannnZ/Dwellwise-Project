import {useState} from 'react';
import {api, layoutLabel, money, type Market, type Schema} from '../../api/client';
import {Icon} from '../../components/Icon';

export default function MarketPanel({metadata,market,onMarket,onError,request=api}: {metadata:Schema['Metadata'];market:Market|null;onMarket:(m:Market)=>void;onError:(e:unknown)=>void;request?:typeof api}) {
  const [areas,setAreas] = useState(['Astoria','Long Island City','Sunnyside']);
  const [layout,setLayout] = useState('All'); const [period,setPeriod] = useState(metadata.latest_period??'');
  const [question,setQuestion] = useState(''); const [busy,setBusy] = useState(false);
  async function query(e:React.FormEvent) {
    e.preventDefault();setBusy(true);
    try {onMarket(await request<Market>('/market/evidence',{areas,layout,period:period||null,question,locale:'en'}));}
    catch(e){onError(e);}finally{setBusy(false);}
  }
  const rents = market?.areas.flatMap(a=>a.records.filter(r=>r.metric==='median_asking_rent').map(r=>({area:a.area,value:r.value})))??[];
  const max = Math.max(...rents.map(r=>r.value),1);
  return <>
    <div className="page-intro"><div><span className="eyebrow">START WITH THE MARKET</span><h1>Understand the market first, then find your direction.</h1><p>Compare area listing statistics for the same month and layout. You can start exploring even if your budget is not settled.</p></div><span className="pill"><Icon name="pin" size={15}/>New York · NYC</span></div>
    <section className="panel market-controls"><form onSubmit={query}>
      <div className="filter-grid"><label>Layout<select aria-label="Layout" value={layout} onChange={e=>setLayout(e.target.value)}>{metadata.layouts.map(v=><option key={v} value={v}>{layoutLabel(v)}</option>)}</select></label>
        <label>Statistics month<input type="month" value={period} onChange={e=>setPeriod(e.target.value)} required/></label>
        <label className="wide">Official guidance keywords<input value={question} onChange={e=>setQuestion(e.target.value)} placeholder="Optional, e.g. deposit, repairs" maxLength={4000}/></label>
        <button className="button primary" disabled={busy||!areas.length}>{busy?'Searching…':'Update market overview'}</button>
      </div>
      <div className="area-chips" aria-label="Areas">{metadata.areas.map(area=><label key={area} className={`choice-chip ${areas.includes(area)?'selected':''}`}><input type="checkbox" checked={areas.includes(area)} onChange={e=>setAreas(prev=>e.target.checked?prev.length<5?[...prev,area]:prev:prev.filter(v=>v!==area))}/>{area}</label>)}</div>
      <p className="small muted">Compare up to 5 areas. These view settings are not saved to your personal requirements.</p>
    </form></section>
    {!market?<section className="empty-state panel"><Icon name="chart" size={38}/><h2>Get to know New York through a few areas</h2><p>Choose areas, a layout and a month to get sourced rents and listing counts.</p><p className="small">Data comes from the official local main database; no model is called.</p></section>:<>
      <div className="section-heading"><div><h2>Area rent overview</h2><p className="muted">{market.period} · {layoutLabel(market.layout)} · Source: StreetEasy</p></div><span className="pill neutral">Real area statistics</span></div>
      <div className="market-cards">{market.areas.map(area=>{
        const rent=area.records.find(r=>r.metric==='median_asking_rent');const inventory=area.records.find(r=>r.metric==='rental_inventory');
        return <article className="panel market-card" key={area.area}><div className="card-heading"><h3>{area.area}</h3><Icon name="pin" size={19}/></div>
          <p className="small muted">Median asking base rent</p><div className="rent-value">{rent?money(rent.value):'Not enough evidence'}{rent&&<span>/ month</span>}</div>
          {rent?<div className="rent-bar" aria-hidden="true"><span style={{width:`${rent.value/max*100}%`}}/></div>:<p className="small">Status: {area.statuses.median_asking_rent}</p>}
          <div className="card-footer"><span>Listings in the month</span><strong>{inventory?`${inventory.value.toLocaleString()} listings`:'Unknown'}</strong></div>
          <details><summary>Source and basis</summary><p className="small">Statistics month: {market.period}. The listing count is the number of ads that appeared during the month, not today's vacancies.</p>{rent?.source_url&&<a href={rent.source_url} target="_blank" rel="noreferrer">View the statistics source <Icon name="link" size={14}/></a>}<p className="evidence-ref">{rent?.evidence_id}</p></details>
        </article>;
      })}</div>
      <div className="notice"><Icon name="info"/><p>Area medians help you understand the market; they do not prove a unit is available now or within your total cost. Private rooms and whole places must be checked separately; room rents cannot be derived from bedroom counts.</p></div>
      {market.knowledge_status!=='not_requested'&&<section className="panel knowledge"><h2>Official renting guidance</h2>{market.passages.length?market.passages.map((p,i)=><article key={i}><h3>{String(p.title)}</h3><p>{String(p.text)}</p><a href={String(p.url)} target="_blank" rel="noreferrer">View the original</a></article>):<p>No usable passages were found this time; try a more specific topic word. Search status: {market.knowledge_status}</p>}<p className="small muted">The text below is quoted from the source, with no model interpretation. The date it was fetched is not the date the rules took effect.</p></section>}
    </>}
  </>;
}
