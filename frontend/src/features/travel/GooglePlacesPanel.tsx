import {useState} from 'react';
import './travel.css';
import {api, type Schema} from '../../api/client';
import {describeRoute, routeSummary} from './routeText';

type Place = Schema['Place'];
type Result = Schema['TravelView'];
type Category = Schema['NearbySearch']['category'];
type Mode = 'drive'|'walk'|'transit';

function routeStatus(result:Result, en:boolean) {
  if(result.status==='ok')return '';
  if(result.status==='limit_reached')return en?'Route limit reached; no further requests were sent.':'路线查询已达本地或服务限额，已停止请求。';
  if(result.error_code==='provider_auth')return en?'The relay declined the credential.':'中转服务未接受凭据。';
  if(result.status==='unsupported')return en?'This time or mode is not supported. Arrive-by works for transit only.':'暂不支持该时间或方式：「几点前到达」只适用于公共交通，驾车和步行需选未来的出发时间。';
  return en?'Routes are unavailable right now.':'路线查询暂时不可用。';
}

/** Text-only Google route from a second Google place to the confirmed destination. */
export function GoogleCommute({destination,project,english=false,disabled=false,request=api}:{
  destination:Place;project?:string;english?:boolean;disabled?:boolean;request?:typeof api;
}) {
  const t=(en:string,zh:string)=>english?en:zh;
  const [query,setQuery]=useState('');
  const [matches,setMatches]=useState<Place[]>([]);
  const [origin,setOrigin]=useState<Place>();
  const [modes,setModes]=useState<Mode[]>(['transit']);
  const [kind,setKind]=useState<'arrival'|'departure'>('arrival');
  const [at,setAt]=useState('');
  const [limit,setLimit]=useState(45);
  const [result,setResult]=useState<Result|null>(null);
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState('');
  const language=english?'en':'zh-CN';
  const labels:Record<Mode,string>={transit:t('Transit','公共交通'),walk:t('Walk','步行'),drive:t('Drive','驾车')};
  async function action(work:()=>Promise<void>) {
    setBusy(true);setNotice('');
    try {await work();} catch(e){setNotice(e instanceof Error?e.message:t('Request failed.','请求失败。'));}
    finally {setBusy(false);}
  }
  async function search() {
    setMatches([]);setOrigin(undefined);setResult(null);
    const data=await request<Result>('/travel/places',{query:query.trim(),city:'New York City',language,purpose:'google_places'},undefined,project);
    setMatches((data.places??[]).filter(p=>p.ref!==destination.ref));
    if(data.status!=='ok')setNotice(data.status==='not_found'?t('No matching places found.','没有找到匹配地点。'):routeStatus(data,english));
  }
  async function confirm(p:Place) {
    const data=await request<Result>('/travel/confirm',{ref:p.ref,confirmed:true},undefined,project);
    setOrigin(data.places?.find(x=>x.ref===p.ref&&x.confirmed));setMatches([]);setResult(null);
  }
  async function route() {
    if(!origin)return;
    setResult(null);
    const data=await request<Result>('/travel/route',{destination_ref:destination.ref,origin_refs:[origin.ref],modes,
      scenario:{kind,at:new Date(at).toISOString()},threshold_minutes:limit,condition_kind:'exploration',language},undefined,project);
    setResult(data);setNotice(routeStatus(data,english));
  }
  const ready=!!origin&&!!at&&modes.length>0&&Number.isInteger(limit)&&limit>=1&&limit<=240;
  return <section className="google-commute" aria-label={t('Commute route','通勤路线')}>
    <h3>{t('Commute route (text only)','通勤路线（文字说明）')}</h3>
    <p className="small muted">{t('Destination','终点')}：{destination.label}</p>
    <fieldset disabled={busy||disabled}>
      <form onSubmit={e=>{e.preventDefault();void action(search);}}>
        <label>{t('Start: place or street address','起点：地点名称或地址')}<input value={query} required maxLength={240} onChange={e=>setQuery(e.target.value)}/></label>
        <button type="submit" disabled={query.trim().length<2}>{t('Find start','查找起点')}</button>
      </form>
      {matches.map(p=><p key={p.ref}>{p.label} {!p.precise&&t('(approximate location)','（近似位置）')} <PlaceCredits place={p}/>
        <button type="button" onClick={()=>void action(()=>confirm(p))}>{t('Use as start','选为起点')}</button></p>)}
      {origin&&<form onSubmit={e=>{e.preventDefault();void action(route);}}>
        <p>{t('Start','起点')}：{origin.label} {!origin.precise&&t('(approximate)','（近似位置，结果不判定达标）')}</p>
        <fieldset><legend>{t('Modes (one request each)','出行方式（每种一次请求）')}</legend>
          {(Object.keys(labels) as Mode[]).map(m=><label className="check" key={m}><input type="checkbox" checked={modes.includes(m)}
            onChange={e=>{setModes(old=>e.target.checked?[...old,m]:old.filter(x=>x!==m));setResult(null);}}/>{labels[m]}</label>)}</fieldset>
        <label>{t('Time','时间类型')}<select value={kind} onChange={e=>{setKind(e.target.value as 'arrival'|'departure');setResult(null);}}>
          <option value="arrival">{t('Arrive by','在此时间前到达')}</option><option value="departure">{t('Depart at','从此时间出发')}</option></select></label>
        <label>{t('Date and time','日期与时间')}（{Intl.DateTimeFormat().resolvedOptions().timeZone}）<input type="datetime-local" value={at} required onChange={e=>{setAt(e.target.value);setResult(null);}}/></label>
        <label>{t('Compare with (minutes)','比较时长（分钟）')}<input type="number" min={1} max={240} value={limit} onChange={e=>{setLimit(Number(e.target.value));setResult(null);}}/></label>
        <button type="submit" disabled={!ready}>{t('Show route','查看路线')}</button>
      </form>}
    </fieldset>
    {result&&<div className="google-route">
      {(result.journeys??[]).map((j,i)=><article key={i}>
        <h4>{labels[j.mode as Mode]} · {j.minutes==null?(j.status==='no_route'?t('no route found','未找到路线'):j.status==='unsupported'?t('not supported for this time','该时间不支持'):t('unknown','时长未知')):t(`about ${Math.round(j.minutes)} min`,`约 ${Math.round(j.minutes)} 分钟`)}
          {j.minutes!=null&&` · ${j.assessment==='meets'?t('within the time compared','在比较时长内'):j.assessment==='exceeds'?t('over the time compared','超过比较时长'):t('not assessed (approximate or test location)','未判定（近似或测试位置）')}`}</h4>
        {routeSummary(j.parts??[],english)&&<p>{routeSummary(j.parts??[],english)}</p>}
        {!!j.parts?.length&&<ol>{describeRoute(j.parts,english).map((line,k)=><li key={k}>{line}</li>)}</ol>}
      </article>)}
      <p className="small muted">Google Maps · {t('checked','查询于')} {new Date(result.checked_at).toLocaleString()}{result.simulated?t(' · synthetic test',' · 合成测试'):''}</p>
      {(result.limitations??[]).map((text,i)=><p className="small muted" key={i}>{text}</p>)}
    </div>}
    {(busy||notice)&&<p role="status">{busy?t('Searching…','正在查询…'):notice}</p>}
  </section>;
}

export function PlaceCredits({place}:{place:Pick<Place,'provider'|'attributions'>}) {
  if(place.provider !== 'Google Maps') return null;
  return <small className="place-credits" translate="no">Google Maps{place.attributions?.map((credit,i)=>
    <span key={i}> · {credit.uri?.startsWith('https://')
      ? <a href={credit.uri} target="_blank" rel="noreferrer">{credit.name}</a> : credit.name}</span>)}</small>;
}

function message(result:Result, en:boolean) {
  if(result.status==='ok')return '';
  if(result.status==='not_found')return en?'No matching places found.':'没有找到匹配地点。';
  if(result.status==='limit_reached')return en?'Location search limit reached.':'地点查询已达限额。';
  if(result.error_code==='provider_auth')return en?'The relay declined the credential.':'中转服务未接受凭据。';
  return en?'Location search is unavailable.':'地点查询暂时不可用。';
}

export default function GooglePlacesPanel({project,initialCenter,english=false,disabled=false,request=api}:{
  request?:typeof api;project?:string;initialCenter?:Place;english?:boolean;disabled?:boolean;
}) {
  const t=(en:string,zh:string)=>english?en:zh;
  const [city,setCity]=useState('New York City');
  const [query,setQuery]=useState('');
  const [matches,setMatches]=useState<Place[]>([]);
  const [center,setCenter]=useState<Place|undefined>(initialCenter);
  const [category,setCategory]=useState<Category>('supermarket');
  const [radius,setRadius]=useState(800);
  const [nearby,setNearby]=useState<Result|null>(null);
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState('');
  const language=english?'en':'zh-CN';
  async function action(work:()=>Promise<void>) {
    setBusy(true);setNotice('');
    try {await work();} catch(e){setNotice(e instanceof Error?e.message:t('Search failed.','查询失败。'));}
    finally {setBusy(false);}
  }
  async function search() {
    setMatches([]);setCenter(undefined);setNearby(null);
    const result=await request<Result>('/travel/places',{query:query.trim(),city:city.trim(),language,purpose:'google_places'},undefined,project);
    setMatches(result.places??[]);setNotice(message(result,english));
  }
  async function confirm(p:Place) {
    const result=await request<Result>('/travel/confirm',{ref:p.ref,confirmed:true},undefined,project);
    setCenter(result.places?.find(x=>x.ref===p.ref&&x.confirmed));setMatches([]);setNearby(null);
  }
  async function searchNearby() {
    if(!center)return;
    setNearby(null);
    const result=await request<Result>('/travel/nearby',{center_ref:center.ref,category,radius_meters:radius,language},undefined,project);
    setNearby(result);setNotice(message(result,english));
  }
  const categories: Record<Category,string>={supermarket:t('Supermarkets','超市'),park:t('Parks','公园'),
    subway_station:t('Subway stations','地铁站'),pharmacy:t('Pharmacies','药店')};
  return <details open={!initialCenter} className="google-places"><summary>{t('Places and nearby amenities','地点与周边配套')}</summary>
    <fieldset disabled={busy||disabled}>
      <p>{t('Location searches go through a relay to Google Maps.','地点查询会通过中转服务发送至 Google Maps。')}</p>
      {!initialCenter&&<form onSubmit={e=>{e.preventDefault();void action(search);}}>
        <label>{t('City','城市')}<input value={city} required maxLength={120} onChange={e=>setCity(e.target.value)}/></label>
        <label>{t('Place or street address','地点名称或地址')}<input value={query} required maxLength={240} onChange={e=>setQuery(e.target.value)}/></label>
        <button type="submit" disabled={query.trim().length<2||city.trim().length<2}>{t('Find places','查找地点')}</button>
      </form>}
      {matches.map(p=><p key={p.ref}>{p.label} {!p.precise&&t('(approximate location)','（近似位置）')} <PlaceCredits place={p}/>
        <button type="button" onClick={()=>void action(()=>confirm(p))}>{t('Search around here','选为搜索中心')}</button></p>)}
      {center&&<form onSubmit={e=>{e.preventDefault();void action(searchNearby);}}>
        <p>{center.label} {!center.precise&&t('(approximate center)','（近似中心）')} <PlaceCredits place={center}/></p>
        <label>{t('Amenity','配套类型')}<select value={category} onChange={e=>{setCategory(e.target.value as Category);setNearby(null);}}>
          {Object.entries(categories).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
        <label>{t('Search radius','搜索半径')}<select value={radius} onChange={e=>{setRadius(Number(e.target.value));setNearby(null);}}>
          {[400,800,1600,3000].map(m=><option key={m} value={m}>{m} m</option>)}</select></label>
        <button type="submit">{t('Find nearby places','查询周边')}</button>
      </form>}
    </fieldset>
    {nearby&&<><p>{categories[category]} · {radius} m · {new Date(nearby.checked_at).toLocaleString()} · Google Maps</p>
      {!!nearby.places?.length&&<ul>{nearby.places.map(p=><li key={p.ref}>{p.label} <PlaceCredits place={p}/></li>)}</ul>}</>}
    {(busy||notice)&&<p role="status">{busy?t('Searching…','正在查询…'):notice}</p>}
    {center&&<GoogleCommute key={center.ref} destination={center} project={project} english={english} disabled={disabled} request={request}/>}
  </details>;
}
