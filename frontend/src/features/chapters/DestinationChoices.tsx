import {lazy,Suspense,useEffect,useState} from 'react';
import {savedMapUrl,staticMap,type Schema} from '../../api/client';
import type {PreviewPlace} from '../../api/stream';
import {PlaceCredits} from '../travel/GooglePlacesPanel';
const RouteMap=lazy(()=>import('../travel/RouteMap'));

export type Purpose = 'school' | 'work' | 'other';
export type PlaceResult = {matched_query?:string;match_numbers?:number[];previewed_refs?:string[];confirmed_query?:string;purpose?:Purpose|null; places?:Schema['Place'][];status?:string;background_retry?:boolean|null;areas_only?:boolean|null};

export function affirmativePurpose(reply:string, purpose:Purpose|null|undefined, allowShort:boolean):Purpose|null|undefined {
  const words=reply.trim().toLowerCase().replace(/[。.!！]+$/u,'');
  if (/^(是的?[，, ]*)?(这里|这儿|这)是我的学校$|^yes[, ]+(this|that) is my school$/.test(words))return 'school';
  if (/^(是的?[，, ]*)?我在这里工作$|^yes[, ]+i work (here|there)$/.test(words))return 'work';
  return allowShort && /^(yes|correct|that's right|是|是的|对|对的|没错|就是这里)$/.test(words)?(purpose??null):undefined;
}

/** Opens the named candidate in Google Maps (name and address, not bare coordinates), so the user sees which place it is. */
export function mapLink(place:Pick<Schema['Place'],'label'>){
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(place.label.replace(/\s·\s/g,', '))}`;
}

function PlaceLine({place,english,className,linked=true}:{place:Schema['Place'];english:boolean;className?:string;linked?:boolean}){
  return <p className={className}>{!place.confirmed&&place.input_postcode&&<><strong>{english
    ?`You entered ZIP ${place.input_postcode}. Google Maps lists a different ZIP for this street address. Please check it before confirming.`
    :`你填写的邮编是 ${place.input_postcode}。Google 地图给同一门牌标注了不同的邮编，请核对下面的地址后再确认。`}</strong><br/></>}{place.label} <PlaceCredits place={place}/>{' '}
    {linked&&<a className="place-map-link" href={mapLink(place)} target="_blank" rel="noreferrer">{english?'View on map':'在地图上查看'}</a>}</p>;
}

// Share one project-bound request between the transient preview and the final message.
export type MapTicket={place:PreviewPlace;project:string;compact:boolean;image:Promise<Blob|null>};
export function startMap(place:PreviewPlace,project:string,english:boolean):MapTicket{
  const compact=window.innerWidth<600;
  return {place,project,compact,image:staticMap(project,{ref:place.ref,compact,language:english?'en':'zh-CN'}).catch(()=>null)};
}
export function EarlyMap({ticket,english}:{ticket:MapTicket;english:boolean}){
  return <div className="destination-choices">
    <p className="destination-address">{ticket.place.label} <PlaceCredits place={ticket.place}/></p>
    <MapPreview place={ticket.place} project={ticket.project} english={english} auto readOnly ticket={ticket}/>
  </div>;
}
function MapPreview({place,project,english,auto,readOnly,ticket}:{place:PreviewPlace;project:string;english:boolean;auto:boolean;readOnly:boolean;ticket?:MapTicket}){
  const [initial]=useState(()=>ticket?.project===project&&ticket.place.ref===place.ref?ticket:undefined);
  const [show,setShow]=useState(auto||!!initial);
  const [url,setUrl]=useState<string>();
  const [failed,setFailed]=useState(false);
  const [compact]=useState(()=>initial?.compact??(window.innerWidth<600));
  useEffect(()=>{
    if(!show)return;
    let disposed=false,objectUrl:string|undefined;
    const timer=setTimeout(()=>{
      const image=initial?.image??staticMap(project,{ref:place.ref,compact,language:english?'en':'zh-CN'});
      void image.then(blob=>{
        if(!blob){if(!disposed)setFailed(true);return;}
        if(disposed)return;
        objectUrl=URL.createObjectURL(blob);
        setUrl(objectUrl);
      }).catch(()=>{if(!disposed)setFailed(true);});
    },0);
    return()=>{disposed=true;clearTimeout(timer);if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[show,project,place.ref,compact,english,initial]);
  if(!show&&!readOnly)return <button className="place-correction" onClick={()=>setShow(true)}>{english?'Preview map here':'在这里预览地图'}</button>;
  if(!show||failed)return <a className="place-map-link" href={mapLink(place)} target="_blank" rel="noreferrer">
    {failed?(english?'Map preview unavailable. Open Google Maps':'地图预览暂不可用，打开 Google 地图'):'Google Maps'}</a>;
  return <a className="destination-static" href={mapLink(place)} target="_blank" rel="noreferrer"
    aria-label={english?`Open ${place.label} in Google Maps`:`在 Google 地图中打开${place.label}`} style={{aspectRatio:compact?'340 / 220':'640 / 300'}}>
    {url?<img src={url} alt={english?`Map showing ${place.label}`:`地点地图：${place.label}`} onError={()=>setFailed(true)}/>:
      <span role="status">{english?'Loading map…':'地图加载中…'}</span>}
  </a>;
}

export default function DestinationChoices({taskId,result,english,confirmedRef,disabled,onChoose,onCorrect,onReply,project,autoMap=false,historical=false,ticket}:{
  taskId?:string;result:PlaceResult;english:boolean;confirmedRef?:string|null;disabled:boolean;
  project?:string;autoMap?:boolean;historical?:boolean;ticket?:MapTicket;
  onChoose:(place:Schema['Place'],purpose:Purpose|null,reply:string)=>void;onCorrect:()=>void;onReply?:(reply:string)=>void;
}){
  // A rendered map belongs to this message. It can stay visible without reusing an expired ref for actions.
  const [shown,setShown]=useState(result.places);
  useEffect(()=>{if(result.places?.length)setShown(result.places);},[result.places]);
  const live=!!result.places?.length;
  const usable=((live?result.places:shown)??[]).filter(place=>!place.simulated);
  const places=usable.filter(place=>place.precise);
  // Broad places that share a name ("Chinatown"): the user says which one; none becomes the destination.
  const areas=!places.length&&result.areas_only?usable:[];
  if(areas.length&&onReply&&!historical&&live)return <div className="destination-choices">
    <p>{english?'Which of these places do you mean?':'你说的是下面哪一处？'}</p>
    {areas.map(place=><div className="destination-alternative" key={place.ref}><PlaceLine place={place} english={english}/>
      <div className="reply-options"><button className="dw-button light small" disabled={disabled} onClick={()=>onReply(english?`I mean ${place.label}.`:`我说的是 ${place.label}。`)}>{english?'This one':'就是这一处'}</button></div>
    </div>)}
    <div className="reply-options"><button className="dw-button light small" disabled={disabled} onClick={onCorrect}>{english?'None of these':'都不是'}</button></div>
  </div>;
  if(!places.length){
    const query=result.confirmed_query||result.matched_query;
    if(!query)return null;
    const numbers=result.match_numbers??[];
    const exact=!!(numbers.length&&taskId&&project);
    const prompt=result.purpose==='work'?(english?'workplace':'工作地点'):result.purpose==='school'?(english?'school':'学校'):(english?'location':'地点');
    return <div className="destination-choices">
      <p className="destination-address">
        {result.confirmed_query?(english?'Confirmed destination · ':'已确认地点 · '):(english?'Location search · ':'地点记录 · ')}
        {exact&&numbers.length>1?query:<a className="place-map-link" href={exact?savedMapUrl(project!,taskId!,numbers[0]):mapLink({label:query})} target="_blank" rel="noreferrer">{query}</a>}
      </p>
      {exact&&numbers.length>1&&<div className="reply-options">{numbers.map(n=><a key={n} className="place-map-link" href={savedMapUrl(project!,taskId!,n)} target="_blank" rel="noreferrer">{english?'Match ':'匹配地点 '}{n}</a>)}</div>}
      {!result.confirmed_query&&!historical&&onReply&&<button className="place-correction" disabled={disabled}
        onClick={()=>onReply(english?`Please look up this ${prompt} again: ${query}`:`请重新查找这个${prompt}：${query}`)}>
        {english?'Check location again':'重新核对地点'}</button>}
    </div>;
  }
  const purpose=result.purpose;
  const confirmed=places.find(place=>place.ref===confirmedRef)??places.find(place=>place.confirmed);
  const binary=places.length===1;
  const readOnly=historical||!live||!!confirmed;
  const question=places.length>1
    ?(english?'Which of these places do you go to?':'你通常去下面哪个地点？')
    :places[0]?.source_type==='GEOMETRIC_CENTER'
      ?(english?'Is this the right building? The pin marks the center. The entrance may be elsewhere.':'是这栋楼吗？地图标记的是建筑中心，具体入口尚未确认。')
    :purpose==='school'?(english?'Is this your school? Please confirm the location.':'这是你的学校吗？请确认一下地点。')
    :purpose==='work'?(english?'Is this where you work?':'这是你上班的地方吗？')
    :(english?'Is this your destination?':'这是你要去的地点吗？');
  return <div className="destination-choices">
    {!readOnly&&<p>{question}</p>}
    {confirmed&&<p>{english?'Confirmed destination':'已确认地点'}</p>}
    {!readOnly&&places.every(place=>place.provider!=='Google Maps')&&<div className="destination-map"><Suspense fallback={<p role="status">{english?'Loading map…':'正在加载地图…'}</p>}><RouteMap places={places.filter(place=>!!place.point)} result={null}/></Suspense></div>}
    {(confirmed?[confirmed]:places).map(place=>{
      const preview=!!project&&place.provider==='Google Maps';
      return <div className={binary?'destination-single':'destination-alternative'} key={place.ref}>
        <PlaceLine place={place} english={english} className="destination-address" linked={!preview}/>
        {preview&&<MapPreview ticket={ticket} place={place} project={project} english={english} auto={!readOnly&&binary&&autoMap} readOnly={readOnly||!!result.previewed_refs?.includes(place.ref)}/>}
        {!readOnly&&!binary&&<div className="reply-options"><button className="dw-button light small" disabled={disabled} onClick={()=>onChoose(place,purpose??null,english?'I confirm this location.':'我确认这个地点。')}>{english?'This location':'这个地点'}</button></div>}
      </div>;
    })}
    {!readOnly&&<div className="reply-options">
      {binary&&<button className="dw-button primary small" disabled={disabled} onClick={()=>onChoose(places[0],purpose??null,english?`Yes, this is my ${purpose==='school'?'school':purpose==='work'?'workplace':'destination'}.`:'是，就是这个地点。')}>{english?'Yes':'是'}</button>}
      <button className="dw-button light small" disabled={disabled} onClick={onCorrect}>{binary?(english?'No':'否'):(english?'A different location':'其他地点')}</button>
    </div>}
  </div>;
}
