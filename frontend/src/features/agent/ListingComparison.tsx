import {money} from '../../api/client';
import {safeUrl} from '../chapters/previewStore';
import {object,objects} from './presentation';
import './ListingComparison.css';

type Fact=Record<string,unknown>;
type Packet={tool_name:string;data_mode:string;payload?:unknown};
type Match={id:string;short:Fact;lead:Fact;facts:Fact;historical:boolean};
type Say=(english:string,chinese:string)=>string;
export function commuteModeLabel(mode:string,t:Say){
  return ({transit:t('Transit','公交'),walk:t('Walk','步行'),drive:t('Drive','驾车'),bicycle:t('Bike','骑车')} as Record<string,string>)[mode]??mode;
}
/** Shortlist commute cell: TravelTime minutes per mode, or why none was computed. */
function commuteCell(commute:Record<string,unknown>,t:Say){
  const minutes=object(commute.minutes);const entries=Object.entries(minutes).filter(([,value])=>typeof value==='number');
  if(commute.status==='computed'&&entries.length){
    const km=typeof commute.straight_line_km==='number'?t(` · ${commute.straight_line_km.toFixed(1)} km`,` · ${commute.straight_line_km.toFixed(1)} 公里`):'';
    return entries.map(([mode,value])=>`${commuteModeLabel(mode,t)} ${Math.round(Number(value))} ${t('min','分钟')}`).join(' · ')+km;
  }
  return t(`Not computed (${String(commute.area??'area unknown')})`,`未计算（${String(commute.area??'区域未知')}）`);
}

// A web candidate's id is its original lead_ref. Never join units by address or row position.
function comparisonRows(packets:Packet[]){
  const leads=new Map<string,Fact>(),rows=new Map<string,Match>();
  for(const packet of packets){
    if(packet.tool_name!=='search_listing_pages')continue;
    const payload=object(packet.payload);
    for(const lead of objects(payload.leads))if(lead.lead_ref)leads.set(String(lead.lead_ref),lead);
    const shortlist=objects(object(payload.shortlist).rows);
    if(shortlist.length<2)continue;
    for(const short of shortlist){
      if(!short.lead_ref)continue;
      const id=String(short.lead_ref);
      rows.set(id,{id,short,lead:leads.get(id)??{},facts:{},historical:false});
    }
  }
  for(const packet of packets){
    if(packet.tool_name!=='compare_candidates')continue;
    for(const facts of objects(object(packet.payload).rows)){
      const historical=facts.historical===true||packet.data_mode==='historical_demo';
      const ref=String(facts.id??facts.listing_id??facts.lead_ref??'');
      const id=(historical?'historical:':'')+(ref||`missing:${rows.size}`);
      const prior=rows.get(id);
      if(prior)prior.facts={...prior.facts,...facts};
      else rows.set(id,{id,short:{},lead:historical?{}:leads.get(ref)??{},facts,historical});
    }
  }
  return [...rows.values()];
}

const number=(value:unknown)=>typeof value==='number'&&Number.isFinite(value)?value:null;
const text=(value:unknown)=>typeof value==='string'?value.trim():'';
const bath=(facts:Fact)=>facts.private_bathroom??object(facts.facilities).private_bathroom;

export default function ListingComparison({packets,english}:{packets:Packet[];english:boolean}){
  const rows=comparisonRows(packets);
  if(!rows.length)return null;
  const t:Say=(en,zh)=>english?en:zh;
  const title=t('Side-by-side comparison','房源对比');
  const hasShortlist=rows.some(r=>r.short.lead_ref);
  const hasCommute=rows.some(r=>object(r.short.commute).status==='computed');
  const totals=rows.some(r=>number(r.facts.total_monthly_cost)!==null);
  const baths=rows.some(r=>typeof bath(r.facts)==='boolean');
  const hasFacts=rows.some(r=>Object.keys(r.facts).length>0);
  const unknown=t('Not stated','未写明');
  const rentLabel=t('Monthly rent','月租');
  const timing=hasCommute?t('Commute & move-in','通勤与入住'):t('Move-in','入住时间');
  const space=t('Space & light','空间与采光');
  const layoutLabel=t('Layout','户型');
  const totalLabel=t('Full monthly cost: ','完整月支出：');
  const bathLabel=t('Private bathroom: ','独立卫浴：');
  const check=t('to be checked','待核实');
  return <section className="agent-evidence shortlist">
    <h3>{title}</h3>
    <table aria-label={title} className={hasShortlist?'with-shortlist':'facts-only'}>
      <colgroup><col/><col/><col/>{hasShortlist&&<col/>}</colgroup>
      <thead><tr><th scope="col">{t('Listing','房源')}</th><th scope="col">{rentLabel}</th>
        <th scope="col">{hasShortlist?timing:layoutLabel}</th>{hasShortlist&&<th scope="col">{space}</th>}</tr></thead>
      <tbody>{rows.map(({id,short,lead,facts,historical},i)=>{
        const name=text(short.title)||text(lead.title)||text(facts.address)||text(lead.address_text)||t(`Listing ${i+1}`,`房源 ${i+1}`);
        const url=safeUrl(text(lead.url))||safeUrl(text(facts.source_url));
        const level=historical?t('Historical listing','历史房源'):short.match_level==='verified_match'?t('Meets your must-haves','满足硬条件'):short.match_level==='potential_match'?t('Could fit','可能合适'):'';
        const area=text(short.area)||text(lead.neighborhood);
        const meta=[level,area].filter(Boolean).join(' · ');
        const layout=object(short.layout);
        const beds=number(facts.bedrooms??layout.bedrooms??lead.bedrooms);
        const bathrooms=number(facts.bathrooms??layout.bathrooms??lead.bathrooms);
        const layoutText=[beds===0?t('Studio','开间'):beds!==null?t(`${beds} bed`,`${beds} 卧`):null,
          bathrooms!==null?t(`${bathrooms} bath`,`${bathrooms} 卫`):null].filter(Boolean).join(' · ');
        const privacy=bath(facts);
        const details=<>{(layoutText||!hasShortlist)&&<span>{layoutText||unknown}</span>}
          {baths&&<small>{bathLabel}{privacy===true?t('Yes','有'):privacy===false?t('No','无'):check}</small>}</>;
        const rent=object(short.rent),limit=object(rent.vs_limit);
        const amount=number(rent.amount??facts.rent??lead.listed_rent);
        const currency=text(facts.currency)||text(lead.currency)||'USD';
        const price=(value:number)=>money(value,currency,english);
        const total=number(facts.total_monthly_cost);
        const gap=number(limit.difference);
        const available=object(short.availability);
        const date=text(available.from);
        const commute=object(short.commute);
        const workspace=text(object(short.workspace).stated)||text(lead.workspace_note)||text(lead.floor_area);
        const light=text(object(short.natural_light).stated)||text(lead.light_note);
        const floor=workspace&&workspace===text(lead.floor_area);
        const compactArea=floor&&workspace.length<=16;
        const quote=(value:string)=>value?<span>“{value}”</span>:<span className="unspecified">{unknown}</span>;
        return <tr key={id}>
          <th scope="row">{url?<a href={url} target="_blank" rel="noreferrer">{name}</a>:name}
            {meta&&<small>{meta}</small>}{hasShortlist&&details}</th>
          <td data-label={rentLabel}>{amount!==null?<strong className="compare-amount">{price(amount)}</strong>:unknown}
            {rent.basis==='net_effective'&&<small>{t('Net effective','净有效租金')}</small>}
            {gap!==null&&(limit.state==='within'||limit.state==='over')&&<small>{limit.state==='within'?t(`${price(gap)} under limit`,`比上限低 ${price(gap)}`):t(`${price(gap)} over limit`,`超上限 ${price(gap)}`)}</small>}
            {totals&&<small>{totalLabel}{total===null?t('Unknown','未知'):price(total)}</small>}</td>
          {hasShortlist?<><td data-label={timing}>
            {hasCommute&&<span>{commuteCell(commute,t)}</span>}
            <span>{date==='now'?t('Available now','现在可入住'):date?<>{t('From ','')}<time dateTime={date}>{date}</time>{t('',' 起')}</>:available.basis==='listed_by_publisher'?t('Listed, date not stated','已挂牌，日期未写明'):unknown}</span>
          </td>
          <td data-label={space}>
            <div><b>{floor?t('Area','面积'):t('Workspace','办公')}</b> {floor?<span className={compactArea?'compare-area':undefined}>{workspace}</span>:quote(workspace)}</div>
            <div><b>{t('Light','采光')}</b> {quote(light)}</div>
          </td></>:<td data-label={layoutLabel}>{details}</td>}
        </tr>;
      })}</tbody>
    </table>
    <footer>
      {hasShortlist&&hasCommute&&<span>{t('TravelTime estimates assume arrival at 9 AM next weekday. Distances are straight-line.','TravelTime 按下一工作日早上 9 点到达估算，距离为直线距离。')}</span>}
      {hasFacts&&!totals&&<span>{totalLabel}{t('Unknown','未知')}</span>}
      {hasFacts&&!baths&&<span>{bathLabel}{check}</span>}
    </footer>
  </section>;
}
