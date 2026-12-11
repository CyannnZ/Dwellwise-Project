import {lazy,Suspense,useEffect,useRef,useState} from 'react';
import {api,layoutLabel,money,type Query,type Listing,type Schema} from '../../api/client';
import {fieldLabels} from '../requirements/RequirementEditor';
import {Icon} from '../../components/Icon';
const ListingMap=lazy(()=>import('./ListingMap'));

export function ListingCard({row,selected,onSelect,comment,pending=false}: {row:Listing;selected:boolean;onSelect:()=>void;comment?:string;pending?:boolean}) {
  const [gallery,setGallery]=useState(false);
  return <article className={`listing-card panel ${selected?'is-selected':''}`}>
    <div className="listing-photo">{row.photos.length?<img src={row.photos[0]} alt={`Original listing photo of ${row.address??'this listing'}`} loading="lazy"/>:<div className="no-photo"><Icon name="home" size={42}/><span>No local photo matched this listing</span></div>}
      <span className="photo-badge">{row.historical?'2016 historical listing':'Observed on the source page'}</span>{row.photos.length>1&&<button className="photo-count" onClick={()=>setGallery(!gallery)} aria-label={`View photos of ${row.address}`}>{row.photos.length} photos</button>}
    </div>
    <div className="listing-body"><div className="listing-title"><h3>{row.address??'Address to be checked'}</h3><Icon name="pin" size={17}/></div><p className="small muted">New York City · original coordinates not verified</p>
      <div className="listing-rent">{money(row.rent,row.currency)}<span>/ month, advertised</span></div>
      <div className="listing-facts"><span>{layoutLabel(row.layout??row.bedrooms)}</span><span>{row.bathrooms==null?'Bathrooms unknown':`${row.bathrooms} bath`}</span><span>Full cost unknown</span></div>
      <div className="facility-tags">{Object.entries(row.facilities).filter(([,v])=>v===true).slice(0,4).map(([key])=><span key={key}>{fieldLabels[key]}</span>)}</div>
      {comment&&<p className="small rationale">{comment}</p>}
      {pending&&<p className="pending-label">Not enough information yet to confirm every hard condition</p>}
      {gallery&&<div className="photo-gallery">{row.photos.slice(1,6).map((url,i)=><img src={url} key={url} alt={`Additional listing photo ${i+2}`} loading="lazy"/>)}</div>}
      <div className="listing-actions"><a href={row.map_url} target="_blank" rel="noreferrer" className="text-link">View location <Icon name="link" size={14}/></a><button className={`button ${selected?'selected-button':'secondary'}`} onClick={onSelect} disabled={pending}><Icon name={selected?'check':'plus'} size={16}/>{selected?'Selected for comparison':'Add to comparison'}</button></div>
      {row.route_url&&<a className="small text-link" href={row.route_url} target="_blank" rel="noreferrer">View the route to your destination in a map service</a>}
    </div>
  </article>;
}

// Column keys of `distance_price_ranges` rows, as produced by backend/app/domain/market/presentation.py.
const PRICE_COLUMNS=['Range (straight line)','Layout','Median asking rent','Typical range (P25–P75)','Sample size','Note'];

export default function ListingPanel({version,query,onQuery,selected,onSelect,onError,currentAvailable,onCompare,onInvalidate,request=api}: {version:number;query:Query|null;onQuery:(q:Query)=>void;selected:string[];onSelect:(id:string)=>void;onError:(e:unknown)=>void;currentAvailable:boolean;onCompare:()=>void;onInvalidate:()=>void;request?:typeof api}) {
  const [mode,setMode]=useState('historical_demo');const [radius,setRadius]=useState(8);const [bedrooms,setBedrooms]=useState<string[]>([]);
  const [center,setCenter]=useState('statistical');const [busy,setBusy]=useState(false);const [photosOnly,setPhotosOnly]=useState(false);
  const [maxSchemes,setMaxSchemes]=useState(4);const [band,setBand]=useState(2);const [minimum,setMinimum]=useState(5);
  const [view,setView]=useState<'eligible'|'near'|'pending'>('eligible');const showPending=view==='pending';const [limit,setLimit]=useState(12);const [scheme,setScheme]=useState<string|null>(null);
  const sequence=useRef(0);
  useEffect(()=>()=>{sequence.current++;},[]);
  function invalidate() {sequence.current++;onInvalidate();}
  async function load(e?:React.FormEvent) {
    e?.preventDefault();invalidate();const requested=sequence.current;setBusy(true);setScheme(null);setLimit(12);
    try {const next=await request<Query>('/listings/query',{state_version:version,mode,center_kind:center,radius_km:radius,bedrooms:bedrooms.map(Number),max_schemes:maxSchemes,distance_band_km:band,min_sample_size:minimum});if(requested===sequence.current)onQuery(next);}
    catch(e){onError(e);}finally{setBusy(false);}
  }
  const recommendation=query?.recommendation;
  const unsupported=!!query&&!recommendation&&!query.pending_issues.length;
  const ids=unsupported?query.rows.map(r=>r.id):view==='pending'?recommendation?.pending_ids??[]:view==='near'?recommendation?.near_budget_ids??[]:recommendation?.eligible_ids??[];
  const lookup=new Map(query?.rows.map(r=>[r.id,r])??[]);
  let rows=ids.map(id=>lookup.get(id)).filter((r):r is Listing=>!!r);
  if(photosOnly)rows=rows.filter(r=>r.photos.length>0);
  const displayed=rows.slice(0,limit);
  const overview=query?.overview;
  const groups=(overview?.rent_statistics as {groups?:{bedrooms:number|null;median:number;n:number;p25:number;p75:number}[]}|undefined)?.groups??[];
  const schemes=(overview?.schemes??[]) as {scheme_id:string;bedrooms:number;area:{min_km:number;max_km:number};rent_distribution:{median:number;n:number};information_gaps:string[];tradeoffs:string[];examples:{record_id:string;address_as_published:string;advertised_rent:number;currency:string;observed_at:string;note:string}[]}[];
  const chosen=schemes.find(s=>s.scheme_id===scheme);
  const priceRanges=(overview?.distance_price_ranges??[]) as Record<string,string|number>[];
  return <>
    <div className="page-intro"><div><h1>Browse and compare listings</h1><p>Filter samples by your confirmed requirements, then compare 2–5 side by side.</p></div><span className="pill amber">{query?.mode==='current_sample'?'Licensed snapshot':'2016 historical sample'}</span></div>
    {query?.recommendation_notice&&<div className="notice warm"><p>{query.recommendation_notice}</p></div>}
    <section className="panel"><form onSubmit={load} className="listing-controls">
      <label>Data source<select aria-label="Data source" value={mode} onChange={e=>{setMode(e.target.value);invalidate();}}><option value="historical_demo">2016 historical sample</option><option value="current_sample">Current licensed snapshot{currentAvailable?'':' (not configured)'}</option></select></label>
      <label>Search center<select aria-label="Search center" value={center} onChange={e=>{setCenter(e.target.value);invalidate();}}><option value="statistical">Statistical reference point of the historical sample</option><option value="destination">Confirmed destination</option></select></label>
      <label>Straight-line radius (km)<input type="number" min="0.5" max="50" step="0.5" value={radius} onChange={e=>{setRadius(Number(e.target.value));invalidate();}}/></label>
      <button className="button primary" disabled={busy}>{busy?'Preparing candidates…':'Generate candidates and overview'}</button>
      <fieldset className="bedroom-filter"><legend>Layouts to view this time (does not change your requirements)</legend>{[0,1,2,3].map(n=><label className="choice-chip" key={n}><input type="checkbox" checked={bedrooms.includes(String(n))} onChange={e=>{setBedrooms(prev=>e.target.checked?[...prev,String(n)]:prev.filter(v=>v!==String(n)));invalidate();}}/>{layoutLabel(n)}</label>)}</fieldset>
      <details className="advanced-controls"><summary>Sample grouping and display settings</summary><div className="filter-grid"><label>Maximum options shown<input type="number" min="1" max="8" value={maxSchemes} onChange={e=>{setMaxSchemes(Number(e.target.value));invalidate();}}/></label><label>Spatial band width (km)<input type="number" min="0.5" max="20" step="0.5" value={band} onChange={e=>{setBand(Number(e.target.value));invalidate();}}/></label><label>Small-sample warning threshold<input type="number" min="2" max="30" value={minimum} onChange={e=>{setMinimum(Number(e.target.value));invalidate();}}/></label></div></details>
    </form></section>
    {!query?<section className="empty-state panel"><Icon name="home" size={38}/><h2>Generate a set of samples first</h2><p>Afterwards you can see the price distribution, a map and specific differences.</p></section>:<>
      <div className="stat-strip">{groups.map((group,i)=><div key={i}><span>{layoutLabel(group.bedrooms)} · {group.n} listings</span><strong>{money(group.median)}</strong><small>Typical sample range {money(group.p25)}–{money(group.p75)}</small></div>)}</div>
      <details className="panel schemes"><summary>Price ranges by straight-line distance and layout</summary><div className="table-scroll"><table><thead><tr>{PRICE_COLUMNS.map(key=><th key={key}>{key}</th>)}</tr></thead><tbody>{priceRanges.map((row,i)=><tr key={i}>{PRICE_COLUMNS.map(key=><td key={key}>{String(row[key]??'Unknown')}</td>)}</tr>)}</tbody></table></div><p className="small muted">Advertised price basis, record level and year are kept comparable; historical ranges are not a price promise.</p></details>
      <details className="panel schemes"><summary>Explore representative options (does not change your requirements)</summary><div className="scheme-grid">{schemes.map(s=><button className={scheme===s.scheme_id?'scheme selected':'scheme'} key={s.scheme_id} onClick={()=>setScheme(s.scheme_id)}><strong>{layoutLabel(s.bedrooms)}</strong><span>{s.area.min_km}–{s.area.max_km} km straight-line range</span><b>{money(s.rent_distribution.median)} / month</b><small>{s.rent_distribution.n} historical listings · learn more</small></button>)}</div>{chosen&&<div className="scheme-detail"><h3>Evidence and gaps for this option</h3>{[...chosen.tradeoffs,...chosen.information_gaps].map((text,i)=><p key={i}>{text}</p>)}<h4>Example listings in this group</h4>{chosen.examples.map(example=><p className="small" key={example.record_id}><strong>{example.address_as_published}</strong> · {money(example.advertised_rent,example.currency)} / month · {example.observed_at.slice(0,10)}<br/>{example.note}</p>)}</div>}</details>
      <div className="section-heading"><div><h2>Specific listings and locations</h2><p className="muted">{query.rows.length} included · {recommendation?.pending_ids.length??0} to check · {recommendation?.excluded_ids.length??0} ruled out</p></div><button className="button secondary" disabled={!query.download_allowed} onClick={()=>{const blob=new Blob([JSON.stringify(query.overview,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='dwellwise-historical-overview.json';a.click();URL.revokeObjectURL(url);}}>Download overview</button></div>
      <Suspense fallback={<div className="map-loading">Preparing the map…</div>}><ListingMap rows={displayed}/></Suspense>
      <div className="results-toolbar"><div className="segmented"><button className={view==='eligible'?'active':''} onClick={()=>setView('eligible')}>Pass checkable conditions {recommendation?.eligible_ids.length??0}</button><button className={view==='near'?'active':''} onClick={()=>setView('near')}>Slightly over budget {recommendation?.near_budget_ids?.length??0}</button><button className={view==='pending'?'active':''} onClick={()=>setView('pending')}>Information to check {recommendation?.pending_ids.length??0}</button></div><label className="check"><input type="checkbox" checked={photosOnly} onChange={e=>setPhotosOnly(e.target.checked)}/>Only show samples with local photos</label></div>
      {!recommendation&&!unsupported?<div className="notice warm"><p>Recommendations paused: resolve or withdraw the pending clarification first.</p></div>:!rows.length?<section className="empty-state panel"><h2>{showPending?'No candidates to check right now':view==='near'?'No candidates slightly over budget':'No option is confirmed to meet every hard condition'}</h2><p>Requirements are never relaxed automatically or filled in with other data. You can look at the list to check, or change your conditions explicitly.</p></section>:<div className="listing-grid">{displayed.map(row=><ListingCard key={row.id} row={row} selected={selected.includes(row.id)} onSelect={()=>onSelect(row.id)} comment={view==='near'?`${money(Number((recommendation?.hard_checks?.[row.id] as {budget_cap?:{gap?:number}}|undefined)?.budget_cap?.gap??0))} over your rent limit, within the ${money(recommendation?.budget_tolerance?.USD??200)} allowance; whether to accept it is up to you.`:recommendation?.comments[row.id]} pending={showPending||unsupported}/>)}</div>}
      {rows.length>limit&&<button className="button secondary load-more" onClick={()=>setLimit(limit+12)}>Show 12 more</button>}
      <p className="small muted ordering-note">{Number((overview?.query_exclusions as Record<string,unknown>|undefined)?.outside_radius??0)} outside the range were not included.</p>
    </>}
    {!!selected.length&&<div className="comparison-tray"><span><strong>{selected.length}</strong> candidates selected</span><p>Compare 2–5 at a time; up to 10 candidates are kept</p><button className="button primary" onClick={onCompare} disabled={selected.length<2||selected.length>5}>Compare selected</button></div>}
  </>;
}
