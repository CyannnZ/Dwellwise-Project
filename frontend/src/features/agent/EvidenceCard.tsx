import {money as formatMoney,uiText} from '../../api/client';
import {object,objects} from './presentation';
import ListingComparison,{commuteModeLabel} from './ListingComparison';

import {safeUrl} from '../chapters/previewStore';

function cited(value:string,source:unknown){
  const href=typeof source==='string'?safeUrl(source):undefined;
  return href?<a href={href} target="_blank" rel="noreferrer">{value}</a>:value;
}

/** Evidence shown under a reply. `english` follows the conversation; it defaults to the interface language. */
export default function EvidenceCard({packet,english}:{packet:{tool_name:string;data_mode:string;payload?:unknown};english?:boolean}){
  const en=english??uiText('en','zh')==='en';
  const t=(e:string,z:string)=>en?e:z;
  const money=(value:number|null|undefined,currency='USD')=>formatMoney(value,currency,en);
  const payload=object(packet.payload);const name=packet.tool_name;
  if(name==='get_requirements'||name==='propose_requirement_update')return null;
  const layoutLabels:Record<string,string>=en?{Studio:'Studio',OneBd:'1-bed',TwoBd:'2-bed',ThreePlusBd:'3-bed+'}:{Studio:'Studio',OneBd:'一居',TwoBd:'两居',ThreePlusBd:'三居及以上'};
  if(name==='compare_living_options'){
    const labels=layoutLabels;
    const options=objects(payload.options);
    const row=(arrangement:string)=>options.filter(option=>option.arrangement===arrangement);
    return <section className="agent-evidence"><h3>{t('Living alone vs sharing','独居与合租对比')} · {String(payload.area_id)} · {String(payload.period)}</h3>
      <div className="living-grid">
        <article><small>{t('On your own (whole place)','自己住（整套）')}</small>{row('solo_whole_unit').map((o,i)=><p key={i}>{labels[String(o.layout)]??String(o.layout)}{t(': ','：')}{typeof o.whole_unit_median==='number'?<>{cited(money(o.whole_unit_median),o.source_url)} {t('/ month','/ 月')}</>:t('no data','暂无统计')}</p>)}</article>
        <article><small>{t('Sharing a whole place (per person, even split)','和室友一起整租（每人，平均分摊假设）')}</small>{row('co_lease_whole_unit').map((o,i)=><p key={i}>{labels[String(o.layout)]??String(o.layout)} ÷ {String(o.people)}{t(' people: ',' 人：')}{typeof o.per_person_equal_split==='number'?<>{t('about ','约 ')}{cited(money(o.per_person_equal_split),o.source_url)}{t(' each',' / 人')}</>:t('no data','暂无统计')}{typeof o.whole_unit_median==='number'?<>{t(' (whole place ','（整套 ')}{cited(money(o.whole_unit_median),o.source_url)}{t(')','）')}</>:''}</p>)}</article>
        <article><small>{t('Renting a room in a shared place','找现成合租房间')}</small><p>{t('No current room prices yet; this needs a live listing search.','暂无当前单间价格数据，需要真实挂牌搜索。')}</p></article>
      </div>
    </section>;
  }
  if(name==='search_listing_pages'||name==='compare_candidates')return <ListingComparison packets={[packet]} english={en}/>;
  if(name==='listing_commute'){
    const journeys=objects(payload.journeys);
    const where=String(payload.listing_address??t('this listing','这套房'));const dest=String(payload.destination??t('your destination','目的地'));
    const title=payload.direction==='from_destination'?t(`${dest} → ${where}`,`${dest} → ${where}`):t(`${where} → ${dest}`,`${where} → ${dest}`);
    const scenario=object(payload.scenario);
    if(payload.status!=='ok')return <section className="agent-evidence"><h3>{t('Commute','通勤')} · {title}</h3><p>{t('Not computed: ','未计算：')}{String(payload.status)}</p></section>;
    return <section className="agent-evidence"><h3>{t('Commute','通勤')} · {title}</h3>
      {journeys.map((journey,i)=><article key={i}>
        <strong>{commuteModeLabel(String(journey.mode),t)} · {typeof journey.minutes==='number'?t(`${Math.round(journey.minutes)} min`,`${Math.round(journey.minutes)} 分钟`):journey.status==='over_search_range'?t('over 4 h','超过 4 小时'):t('no route found','未找到路线')}</strong>
        {objects(journey.parts).length>0&&<ol>{objects(journey.parts).map((part,j)=><li key={j}>{[part.line?`${String(part.mode)} ${String(part.line)}`:String(part.mode),
          part.departure_stop&&part.arrival_stop?`${String(part.departure_stop)} → ${String(part.arrival_stop)}`:null,
          typeof part.minutes==='number'?t(`${Math.round(part.minutes)} min`,`${Math.round(part.minutes)} 分钟`):null].filter(Boolean).join(' · ')}</li>)}</ol>}
      </article>)}
      <small>{String(scenario.label??'')}{typeof payload.straight_line_km==='number'?t(` · ${payload.straight_line_km.toFixed(1)} km straight-line`,` · 直线 ${payload.straight_line_km.toFixed(1)} 公里`):''} · TravelTime</small>
    </section>;
  }
  const evidence=(name==='get_market_evidence_batch'||name==='query_market_comparison')?objects(payload.items).map(item=>object(item.evidence)):name==='get_market_evidence'?[payload]:[];
  if(evidence.length){
    // A comparison returns one entry per area and layout: pool the rows so each area shows once,
    // with one tag per layout. With no statistics at all, the card is left out.
    const rows=evidence.flatMap(entry=>objects(object(entry.market).rows));
    if(!rows.length)return null;
    const groups=new Map<string,Record<string,unknown>[]>();
    for(const row of rows){
      const key=[row.area_id??row.borough,row.metric,row.period].map(String).join('|');
      groups.set(key,[...(groups.get(key)??[]),row]);
    }
    return <section className="agent-evidence">
    <h3>{t('Area rent statistics','区域租金统计')}</h3>
    <div className="agent-facts">{[...groups.values()].map((group,i)=>{
        const first=group[0];
        const rent=first.metric==='median_asking_rent';
        const inventory=first.metric==='rental_inventory';
        return <article key={i}>
          <div className="market-line">
            <strong>{String(first.area_id??first.borough??t('Area','查询区域'))}</strong>
          <div className="evidence-tags">{group.map((row,j)=>{
            const layout=String(row.layout??row.unit_type??'');
            const label=layoutLabels[layout]??(layout||t('Layout','对应户型'));
            const value=typeof row.value==='number'
              ?(rent?money(row.value,String(row.currency??'USD')):row.value.toLocaleString()+(inventory&&!en?' 条':''))
              :t('unknown','未知');
            const href=typeof row.source_url==='string'?safeUrl(row.source_url):undefined;
            const body=<><span>{label}</span><b>{value}</b></>;
            return href
              ?<a key={j} className="evidence-tag" href={href} target="_blank" rel="noreferrer" title={t('Open the original source','查看原始来源')}>{body}</a>
              :<span key={j} className="evidence-tag">{body}</span>;
          })}</div>
          </div>
          <small>{rent?t('Median asking rent','挂牌月租中位数'):inventory?t('Listings seen that month','当月观察到的挂牌'):String(first.metric??'')} · {t('Month: ','统计月份：')}{String(first.period??t('not stated','未明确'))}</small>
        </article>;
      })}</div>
  </section>;
  }
  const rows=objects(payload.rows);
  if(rows.length)return <details className="agent-evidence"><summary>{t(`See ${rows.length} historical listings`,`查看 ${rows.length} 条历史样本`)}</summary><div className="agent-facts">{rows.map((row,i)=><article key={i}><strong>{String(row.address??t(`Listing ${i+1}`,`样本 ${i+1}`))}</strong><p>{t('Advertised rent: ','广告月租：')}{money(typeof row.rent==='number'?row.rent:null,String(row.currency??'USD'))}</p><p>{row.bedrooms==null?t('Bedrooms to be checked','卧室数待核实'):t(`${row.bedrooms} bedrooms`,`${row.bedrooms} 间卧室`)} · {row.bathrooms==null?t('Bathrooms to be checked','卫生间数待核实'):t(`${row.bathrooms} bathrooms`,`${row.bathrooms} 间卫生间`)}</p><p>{t('Full monthly cost: ','完整月支出：')}{money(typeof row.total_monthly_cost==='number'?row.total_monthly_cost:null)}</p><p>{t('Private bathroom: ','独立卫浴：')}{row.private_bathroom===true?t('stated on the listing','有明确记录'):t('to be checked','待核实')}</p></article>)}</div></details>;
  if(name==='request_recommendations')return <section className="agent-evidence"><h3>{t('Check against your confirmed requirements','已确认条件的规则检查')}</h3><p>{t(`Comparable: ${Array.isArray(payload.eligible_ids)?payload.eligible_ids.length:0}; to check: ${Array.isArray(payload.pending_ids)?payload.pending_ids.length:0}; ruled out: ${Array.isArray(payload.excluded_ids)?payload.excluded_ids.length:0}.`,`可比较样本：${Array.isArray(payload.eligible_ids)?payload.eligible_ids.length:0}；待核样本：${Array.isArray(payload.pending_ids)?payload.pending_ids.length:0}；排除样本：${Array.isArray(payload.excluded_ids)?payload.excluded_ids.length:0}。`)}</p></section>;
  return null;
}
