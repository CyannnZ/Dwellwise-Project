import {Icon} from '../../components/Icon';
import {safeUrl} from '../chapters/previewStore';
import {commuteModeLabel} from './ListingComparison';
import {object,objects} from './presentation';
import './CommuteComparison.css';

type Packet={tool_name:string;payload?:unknown};
type Row={address:string;url?:string;minutes:Map<string,number|null>};
type Group={destination:string;returnTrip:boolean;scenario:Record<string,unknown>;order:Set<string>;rows:Map<string,Row>};
const supported=new Set(['walk','drive','transit']);

function allWalking(journey:Record<string,unknown>){
  const parts=objects(journey.parts);
  return !journey.parts_omitted&&parts.length>0&&parts.every(part=>part.mode==='walk'||part.mode==='walking');
}

// Keep separate estimates for different arrival times and for the return trip.
function comparisons(packets:Packet[]){
  const groups=new Map<string,Group>();
  for(const packet of packets){
    if(packet.tool_name!=='listing_commute')continue;
    const p=object(packet.payload),scenario=object(p.scenario);
    if(p.status!=='ok'||p.simulated||typeof p.listing_address!=='string'||!p.listing_address.trim())continue;
    const destination=String(scenario.destination_label||p.destination||'');
    const key=JSON.stringify([destination,p.direction,scenario.kind,scenario.at||scenario.label]);
    const group:Group=groups.get(key)??{destination,returnTrip:p.direction==='from_destination',scenario,order:new Set(),rows:new Map()};
    const url=safeUrl(typeof p.listing_url==='string'?p.listing_url:null);
    const id=url||p.listing_address;
    const row:Row=group.rows.get(id)??{address:p.listing_address,url,minutes:new Map()};
    if(Array.isArray(scenario.mode_order))for(const mode of scenario.mode_order)if(supported.has(mode))group.order.add(mode);
    for(const journey of objects(p.journeys)){
      const {mode,status,minutes}=journey;
      if(status!=='ok'||typeof mode!=='string'||!supported.has(mode)||typeof minutes!=='number'||!Number.isFinite(minutes)||minutes<0)continue;
      group.order.add(mode);
      // A transit request can return a walk-only route. Keep the column, without reporting a ride.
      if(mode==='transit'&&allWalking(journey)){
        if(!row.minutes.has(mode))row.minutes.set(mode,null);
      }else row.minutes.set(mode,Math.round(minutes));
    }
    if(row.minutes.size){
      group.rows.set(id,row);
      groups.set(key,group);
    }
  }
  return groups;
}

function timeLabel(scenario:Group['scenario'],english:boolean){
  const at=new Date(String(scenario.at));
  if(!Number.isFinite(at.getTime()))return String(scenario.label||'');
  const locale=english?'en-US':'zh-CN',timeZone='America/New_York';
  const day=at.toLocaleDateString(locale,{timeZone,month:'short',day:'numeric',weekday:'short'});
  const time=at.toLocaleTimeString(locale,{timeZone,hour:'numeric',minute:'2-digit'});
  const arrival=scenario.kind==='arrival';
  const assumed=scenario.default_time??String(scenario.label).includes('fixed assumption');
  const prefix=assumed?(english?'Default · ':'默认 · '):'';
  return prefix+day+' · '+(english?(arrival?'Arrive by ':'Leave at ')+time:time+(arrival?' 到达':' 出发'));
}

export default function CommuteComparison({packets,english}:{packets:Packet[];english:boolean}){
  const t=(en:string,zh:string)=>english?en:zh;
  return <>{[...comparisons(packets)].map(([key,group])=>{
    const rows=[...group.rows.entries()];
    const modes=[...group.order].filter(mode=>rows.some(([,row])=>row.minutes.has(mode)));
    const heading=group.destination?(group.returnTrip?t('From ','出发地 '):t('To ','目的地 '))+group.destination:t('Commute','通勤');
    const time=timeLabel(group.scenario,english);
    return <section key={key} className="commute-comparison">
      <div className="commute-heading">
        <strong><Icon name="pin" size={18}/>{heading}</strong>
        <span title={t('TravelTime estimate · New York time','TravelTime 预计用时 · 纽约时间')}>{time}</span>
      </div>
      <table aria-label={`TravelTime · ${heading} · ${time}`}>
        <colgroup><col style={{width:modes.length===3?'40%':modes.length===2?'48%':'62%'}}/><col span={modes.length}/></colgroup>
        <thead><tr><th scope="col">{group.returnTrip?t('To','到达地'):t('From','出发地')}</th>
          {modes.map(mode=><th key={mode} scope="col"><span><Icon name={mode} size={18}/>{commuteModeLabel(mode,t)}</span></th>)}
        </tr></thead>
        <tbody>{rows.map(([id,row])=><tr key={id}>
          <th scope="row">{row.url?<a target="_blank" rel="noopener noreferrer" href={row.url}>{row.address}</a>:row.address}</th>
          {modes.map(mode=>{
            const minutes=row.minutes.get(mode);
            return <td key={mode}>{minutes!=null?minutes+t(' min',' 分钟'):
              <span aria-label={minutes===null?t('Walking only','全程步行'):t('Unavailable','暂无数据')}>—</span>}</td>;
          })}
        </tr>)}</tbody>
      </table>
    </section>;
  })}</>;
}
