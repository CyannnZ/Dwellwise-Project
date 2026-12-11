import {uiText,type Schema,type Session} from '../../api/client';
import {changeText,object,objects,readableAnswer} from '../agent/presentation';
import type {Chapter,Property,Requirement} from './types';
import {safeUrl} from './previewStore';

const labels:Record<string,string>={pets:'Pets',commute_transit:'Transit',commute_walk:'Walk',commute_drive:'Drive',commute_bicycle:'Bike',rental_scope:'Rental type',occupants:'Occupants',budget_cap:'Rent limit',ideal_budget:'Target rent',move_in:'Move-in',layout:'Layout',lease_months:'Lease Length',cats_allowed:'Cats',dogs_allowed:'Dogs',destination:'Destination',commute_mode:'Travel mode',ideal_commute:'Target commute',commute_cap:'Commute limit',living_arrangement:'Household',has_car:'Car',parking:'Parking',laundry_in_unit:'In-unit laundry',laundry_available:'Laundry',private_bathroom:'Private bathroom',max_bedrooms:'Bedroom limit',max_bathrooms:'Bathroom limit',shared_occupancy_limit:'Housemates',elevator:'Elevator',air_conditioning:'Air conditioning',accessible:'Accessibility',priorities:'Priorities',concessions:'Flexibility',exploration_selection:'Exploration',preferred_areas:'Areas',rent_split:'Rent split'};
const basic=['rental_scope','budget_cap','pets','occupants','commute_transit','commute_walk','move_in','ideal_budget','layout','destination','commute_mode','ideal_commute','lease_months'];
export function requirementsFor(session:Session):Requirement[]{
  return Object.entries(session.document.requirements??{}).filter(([field,slot])=>basic.includes(field)||slot.status!=='unset').map(([field,slot])=>({
    id:field,field,label:field.startsWith('custom:')?String(object(slot.value).label??field):labels[field]??field,// The row already shows the label, so drop the "Label: " / "标签：" prefix from the text.
    value:slot.status==='active'?changeText(field,slot.value).replace(/^[^：:]{1,40}(：|:\s)/,''):slot.status==='skipped'?uiText('Skipped for now','暂时跳过'):slot.status==='withdrawn'?uiText('Removed','已撤回'):null,
    kind:slot.kind??'unknown',confirmed:slot.confirmed??false,
  }));
}
function text(value:unknown):string|null{return typeof value==='string'&&value.trim()?value:null;}
const fitGroups={recommended:['Meets your must-haves','满足硬条件'],near_budget:['Slightly over your rent limit','略超预算上限'],needs_check:['Needs checking','待核实']} as const;
// match_level (host): only a verified match is called "meets your must-haves".
const matchLevels={verified_match:['Meets your must-haves','满足硬条件'],potential_match:['Could fit — some details to confirm','可能合适，部分信息待确认'],missing_info:['Missing information','信息不全，待核实']} as const;
/** Group label and what still needs checking, from the host's three-state check of a web lead. */
export function leadFit(value:unknown):Property['fit']{
  const fit=object(value);const group=fit.group;
  if(group!=='recommended'&&group!=='near_budget'&&group!=='needs_check')return undefined;
  const unknown=Object.keys(object(fit.hard_unknown)).map(field=>field==='risk_review'?uiText('Risk notes need your review','风险提示需你先核对')
    :field==='availability'?uiText('Ask the landlord if it is still for rent','请先向房东确认是否仍在出租'):labels[field]??field);
  const near=(Array.isArray(fit.hard_near)?fit.hard_near:[]).map(field=>uiText(`${labels[String(field)]??field}: slightly over`,`${labels[String(field)]??field}：略超`));
  const asked=(Array.isArray(fit.ask_publisher)?fit.ask_publisher:[]).map(field=>uiText(`${labels[String(field)]??field}: not stated on the page`,`${labels[String(field)]??field}：页面未写明`));
  const unchecked=Array.isArray(fit.unverified_must_haves)&&fit.unverified_must_haves.includes('page_facts_not_host_checked')
    ?[uiText('Page details not double-checked by us','页面信息未经我们复核')]:[];
  const level=fit.match_level;
  const [english,chinese]=level==='verified_match'||level==='potential_match'||level==='missing_info'
    ?(group==='near_budget'?fitGroups.near_budget:matchLevels[level]):fitGroups[group];
  return {group,label:uiText(english,chinese),toVerify:[...near,...unknown,...(level?asked:[]),...(level?unchecked:[])]};
}
const commuteModes:Record<string,string>={transit:'Transit',walk:'Walk',drive:'Drive',bicycle:'Bike'};
/** One line per listing from the host's TravelTime commute: minutes per mode, destination, straight-line distance. */
export function commuteText(value:unknown):{line:string;basis:string|null}|null{
  const commute=object(value);
  if(commute.status!=='ok')return null;
  const modes=objects(commute.modes).flatMap(row=>{
    const label=commuteModes[String(row.mode)]??String(row.mode);
    if(row.status==='ok'&&typeof row.minutes==='number'&&Number.isFinite(row.minutes)&&row.minutes>=0)return [`${label} ${Math.round(row.minutes)} min`];
    return [];
  });
  if(!modes.length)return null;
  const destination=text(commute.destination);const km=typeof commute.straight_line_km==='number'?commute.straight_line_km:null;
  const line=[modes.join(' · ')+(destination?` to ${destination}`:''),km===null?null:`${km.toFixed(1)} km straight-line`].filter(Boolean).join(' · ');
  const scenario=text(object(commute.scenario).label);const source=text(commute.source);
  const basis=[scenario,source&&`estimated by ${source}`,commute.verified===true?null:'endpoints not exact, not used for your conditions'].filter(Boolean).join('; ');
  return {line,basis:basis||null};
}
function photo(value:unknown){return typeof value==='string'&&(value.startsWith('/api/v1/media/')||!!safeUrl(value))?value:null;}
export function evidenceProperties(packet:Schema['AdvisorEvidence']):Property[]{
  const payload=object(packet.payload);const leads=objects(payload.leads);const rows=leads.length?leads:objects(payload.rows);
  return rows.flatMap(row=>{
    const id=text(row.lead_ref)??text(row.id);if(!id)return [];
    const historical=row.historical===true||/historical/.test(packet.data_mode);
    const address=text(row.address_text)??text(row.address);const url=safeUrl(text(row.url)??text(row.source_url))??null;
    const rent=typeof row.listed_rent==='number'?row.listed_rent:typeof row.rent==='number'?row.rent:null;
    const summary=[rent===null?'Rent unknown':`${row.currency??'USD'} ${rent.toLocaleString()}/mo`,row.bedrooms===null||row.bedrooms===undefined?'Bedrooms unknown':`${row.bedrooms} bed`,row.bathrooms===null||row.bathrooms===undefined?'Baths unknown':`${row.bathrooms} bath`].join(' · ');
    const layout=[row.bedrooms===0?'Studio':typeof row.bedrooms==='number'?`${row.bedrooms} bed`:null,typeof row.bathrooms==='number'?`${row.bathrooms} bath`:null].filter(Boolean).join(' · ');
    const photos=(Array.isArray(row.photos)?row.photos:[]).map(photo).filter((url):url is string=>!!url);
    const basis=row.availability_basis==='listed_by_publisher'?uiText("Listed on the publisher's current availability page",'出现在发布方当前在租列表中')
      :row.availability_basis==='unstated_private'?uiText('Not stated by the landlord; confirm before visiting','房东页面未写明是否仍在出租，看房前请先确认'):null;
    const unit=text(row.unit_label);
    const net=typeof row.net_effective_rent==='number'?row.net_effective_rent:null;
    const rentText=rent!==null?`USD ${rent.toLocaleString()}/mo`
      :net!==null?uiText(`Net effective USD ${net.toLocaleString()}/mo (free months spread over the lease; lease rent not stated)`,`净有效价 USD ${net.toLocaleString()}/月（免租摊算后的平均数，合同月租未写明）`):null;
    const commute=commuteText(row.commute);
    const currentListing=leads.length?{rent:rentText,offer:text(row.offer_note),moveIn:text(row.move_in_note),commute:commute?.line??null,commuteBasis:commute?.basis??null,layout:[unit&&`#${unit.replace(/^#+\s*/,'')}`,layout].filter(Boolean).join(' · ')||null,area:text(row.floor_area),fees:text(row.fees_mentioned),availability:text(row.availability_evidence)??basis,photos}:undefined;
    return [{id,currentListing,fit:leads.length?leadFit(row.fit):undefined,title:text(row.title)??address??'Rental listing',address,description:text(row.summary)??summary,summary,
      photo:photos[0]??null,rating:null,category:null,hours:null,phone:null,website:null,
      directions:safeUrl(text(row.route_url)??text(row.map_url))??null,sourceUrl:url,observedAt:text(row.observed_at)??text(payload.searched_at),
      provenance:historical?'historical_listing' as const:'dynamic_observation' as const}];
  });
}
/** Interface language: the page's declared lang (set by the UI), else the browser language. */
export function interfaceLanguage(){
  if(typeof document!=='undefined'&&document.documentElement.lang)return document.documentElement.lang;
  return typeof navigator==='undefined'?'en':navigator.language;
}
/** Fixed opening line (no model call): city from the backend session, text in the interface language. */
export function greeting(city:Session['city'],language:string=interfaceLanguage()){
  const zh=language.toLowerCase().startsWith('zh');
  const name=city?(zh?city.names.zh:city.names.en)??city.names.en??city.id:null;
  return zh
    ?`你好，${name?`欢迎来${name}`:'欢迎'}！你平时主要去哪儿？学校、公司，还是别的地方？`
    :`Hi, welcome${name?` to ${name}`:''}! Where will you be heading most days — school, work, or somewhere else?`;
}
export function chapterFrom(project:Schema['Project'],session:Session,history:Schema['AgentHistory']):Chapter {
  const properties=new Map<string,Property>();const perTask=new Map<string,Property[]>();
  for(const task of history.tasks){
    const matches=new Map<string,Property>();
    for(const packet of task.result?.evidence??[])for(const property of evidenceProperties(packet)){
      if(!properties.has(property.id))properties.set(property.id,property);
      if(!matches.has(property.id))matches.set(property.id,property);
    }
    perTask.set(task.id,[...matches.values()]);
  }
  const messages:Chapter['messages']=history.messages.map(message=>{
    const matches=message.role==='assistant'?perTask.get(message.task_id??''):undefined;
    return {id:message.request_id,role:message.role,images:message.images,attachments:message.listing_ids,
      text:message.role==='assistant'?readableAnswer(message.text):message.text,taskId:message.task_id??undefined,
      matches,propertyIds:matches?.map(p=>p.id)};
  });
  if(!messages.length||messages[0].role==='user'&&!history.has_earlier){
    messages.unshift({id:'welcome',role:'assistant',text:greeting(session.city)});
  }
  return {id:project.id,ownerId:'server',title:project.title,city:session.city?.names.en??'New York',state:'New York',updatedAt:project.updated_at,
    messages,
    requirements:requirementsFor(session),properties:[...properties.values()],wishlist:[],draft:'',attachments:[],
    mapPoint:project.map_point as {x:number;y:number}};
}
export function evidenceUrls(packets:Schema['AdvisorEvidence'][]):Set<string>{
  const result=new Set<string>();const walk=(value:unknown)=>{if(Array.isArray(value))value.forEach(walk);else if(value&&typeof value==='object')for(const [key,item] of Object.entries(value)){if(['url','source_url'].includes(key)&&typeof item==='string'&&safeUrl(item))result.add(item);else if(typeof item==='object')walk(item);}};walk(packets);return result;
}
