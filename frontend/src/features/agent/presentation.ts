import {money} from '../../api/client';
export const toolLabels:Record<string,string>={travel_find_destination:'Find place candidates',query_market_comparison:'Compare market evidence across areas and layouts',get_requirements:'Check existing requirements',propose_requirement_update:'Draft requirement changes',get_market_evidence:'Query local market evidence',get_market_evidence_batch:'Compare local market evidence in bulk',query_candidate_inventory:'View historical samples',get_candidate_page:'Read sample details',request_recommendations:'Check confirmed conditions',compare_candidates:'Compare selected samples'};
export const statusLabels:Record<string,string>={success:'Done',rejected:'Needs changes',error:'Not finished',unavailable:'Unavailable',skipped:'Skipped'};
// Chinese labels for proposal text shown in Chinese replies (advisor replies follow the user's language).
const fieldLabels:Record<string,string>={pets:'有无宠物',commute_transit:'Transit',commute_walk:'Walk',commute_drive:'Drive',commute_bicycle:'Bike',
  private_bathroom:'独立使用的卫生间',max_bedrooms:'卧室数量上限',max_bathrooms:'卫生间数量上限',shared_occupancy_limit:'合租人数上限',destination:'通勤目的地',has_car:'是否有车',commute_mode:'通勤方式',occupants:'居住人数',
  living_arrangement:'居住安排',rental_scope:'整租 / 合租',layout:'户型',ideal_budget:'理想预算',budget_cap:'明确预算上限',ideal_commute:'理想通勤',commute_cap:'通勤上限',move_in:'入住日期',
  lease_months:'租期（月）',laundry_in_unit:'室内洗衣机',laundry_available:'洗衣设施',elevator:'电梯',cats_allowed:'允许养猫',dogs_allowed:'允许养狗',parking:'停车',air_conditioning:'空调',accessible:'无障碍设施',
  priorities:'软目标优先关系',concessions:'条件性让步'};
export function object(value:unknown):Record<string,unknown>{return value&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:{};}
export function objects(value:unknown):Record<string,unknown>[] {return Array.isArray(value)?value.map(object):[];}
const choices:Record<string,string>={whole_unit:'整租',shared:'合租或现成房间',either:'整租与合租均可探索',alone:'独居',partner:'与伴侣同住',family:'与家人同住',roommates:'与室友同住',studio:'开间',one_bedroom:'一卧室',two_bedroom:'两卧室',three_plus:'三卧及以上',transit:'公共交通',walk:'步行',bicycle:'骑行',drive:'驾车',compare:'暂未决定，先比较',yes:'有',no:'没有'};
const choicesEn:Record<string,string>={whole_unit:'Whole place',shared:'Shared or a room',either:'Whole place or shared',alone:'Alone',partner:'With a partner',family:'With family',roommates:'With roommates',studio:'Studio',one_bedroom:'1 bedroom',two_bedroom:'2 bedrooms',three_plus:'3+ bedrooms',transit:'Transit',walk:'Walk',bicycle:'Bike',drive:'Drive',compare:'Not decided yet',yes:'Yes',no:'No'};
const labelsEn:Record<string,string>={destination:'Destination',has_car:'Car',commute_mode:'Travel mode',parking:'Parking',occupants:'Occupants',living_arrangement:'Household',rental_scope:'Rental type',layout:'Layout',private_bathroom:'Private bathroom',max_bedrooms:'Bedroom limit',max_bathrooms:'Bathroom limit',shared_occupancy_limit:'Housemates',ideal_budget:'Target rent',budget_cap:'Rent limit',ideal_commute:'Target commute',commute_cap:'Commute limit',move_in:'Move-in',lease_months:'Lease length',laundry_in_unit:'In-unit laundry',laundry_available:'Laundry',cats_allowed:'Cats',dogs_allowed:'Dogs',elevator:'Elevator',air_conditioning:'Air conditioning',accessible:'Accessibility',priorities:'Priorities',concessions:'Flexibility',pets:'Pets'};
const modeNames:Record<string,string>={transit:'transit',walk:'walk',bicycle:'bike',drive:'drive'};
function englishDefault(){return typeof document==='undefined'||!(document.documentElement.lang||'').toLowerCase().startsWith('zh');}
/** Several accepted travel modes read as "Transit or walk" / "公共交通或步行". */
function modesText(value:unknown[],english:boolean){
  if(english){const words=value.map(x=>modeNames[String(x)]??String(x));const text=words.slice(0,-1).join(', ')+' or '+words.at(-1);return text.charAt(0).toUpperCase()+text.slice(1);}
  return value.map(x=>choices[String(x)]??String(x)).join('或');
}
/** Move-in in the user's own words when given ("around March"), else the dates. */
export function moveInText(data:Record<string,unknown>,english:boolean){
  if(typeof data.text==='string'&&data.text.trim())return data.text;
  if(!data.earliest)return english?'not set':'未设定';
  return data.earliest===data.latest?String(data.earliest):`${data.earliest}${english?' to ':' 至 '}${data.latest}`;
}
export function changeText(field:string,value:unknown,operation='set',english:boolean=englishDefault()):string {
  if(english)return changeTextEn(field,value,operation);
  const label=fieldLabels[field]??'这项要求';const data=object(value);
  if(field==='commute_mode'&&Array.isArray(value)&&operation==='set')return `${label}：${modesText(value,false)}`;
  if(operation==='withdraw')return `撤回${label}`;
  if(operation==='skip')return `${label}暂时跳过`;
  if(operation==='uncertain')return `${label}尚未确定`;
  if(field.startsWith('custom:'))return `${data.label??'补充条件'}：${data.description??'未确定'}`;
  if(['commute_transit','commute_walk','commute_drive','commute_bicycle'].includes(field))return `${field.replace('commute_','')}:${data.comparison==='lt'?'<':'≤'}${data.minutes}min`;
  if(field==='pets')return value?'Yes':'No';
  if(field==='max_bedrooms')return `最多 ${value} 间卧室`;
  if(field==='max_bathrooms')return `最多 ${value} 间卫生间`;
  if(field==='private_bathroom')return value?'需要独立使用的卫生间':'不要求独立使用卫生间';
  if(field==='shared_occupancy_limit')return `合租最多 ${data.max_people} 人（${data.count_basis==='total_occupants'?'包括自己':'不包括自己'}）`;
  if(field==='destination')return `${label}：${String(data.address??'待确认具体地点')}`;
  if(field==='budget_cap'||field==='ideal_budget')return `${label}：${money(typeof data.amount==='number'?data.amount:null,String(data.currency??'USD'))} / 月（${data.basis==='monthly_total'?'租金与强制月费合计':'基础月租'}）`;
  if(field==='layout')return [Array.isArray(data.accepted)&&data.accepted.length?`愿意考虑 ${data.accepted.map(x=>choices[String(x)]??'其他户型').join('、')}`:'',Array.isArray(data.excluded)&&data.excluded.length?`不考虑 ${data.excluded.map(x=>choices[String(x)]??'其他户型').join('、')}`:''].filter(Boolean).join('；');
  if(field==='move_in')return `入住时间：${moveInText(data,false)}`;
  if(field==='ideal_commute'||field==='commute_cap')return `${label}：${value} 分钟`;
  if(field==='occupants')return `需要满足 ${value} 人的居住容量`;
  if(field==='lease_months')return `租期：${value} 个月`;
  if(field==='preferred_areas'&&Array.isArray(value))return `想看的区域：${value.map(String).join('、')}`;
  if(field==='rent_split'){const v=object(value);const m:Record<string,string>={equal:'平均分',by_room_size:'按房间大小',by_income:'按收入',fixed_shares:'按固定比例',other:'其他'};return `租金分摊：${m[String(v.method)]??String(v.method)}${v.note?`（${String(v.note)}）`:''}`;}
  if(typeof value==='boolean')return `${label}：${value?'需要或允许':'不要求或不允许'}`;
  if(typeof value==='string')return `${label}：${choices[value]??value}`;
  if(field==='priorities'&&Array.isArray(value))return value.map(item=>{const p=object(item);return `${fieldLabels[String(p.higher)]??'一项目标'}优先于${fieldLabels[String(p.lower)]??'另一项目标'}`;}).join('；');
  if(field==='concessions'&&Array.isArray(value))return value.map(item=>{const p=object(item);return `在${fieldLabels[String(p.if_field)]??'指定条件'}${p.equals?'满足':'不满足'}时，${fieldLabels[String(p.relax_field)]??'软目标'}最多放宽 ${p.extra} ${p.currency??'分钟'}`;}).join('；');
  return `${label}需要进一步核对`;
}
function changeTextEn(field:string,value:unknown,operation:string):string {
  const label=labelsEn[field]??(field.startsWith('custom:')?'Extra condition':'This requirement');const data=object(value);
  if(operation==='withdraw')return `Remove ${label.toLowerCase()}`;
  if(operation==='skip')return `${label}: skipped for now`;
  if(operation==='uncertain')return `${label}: not decided yet`;
  if(field.startsWith('custom:'))return `${data.label??'Extra condition'}: ${data.description??'not decided'}`;
  if(['commute_transit','commute_walk','commute_drive','commute_bicycle'].includes(field))return `${modeNames[field.replace('commute_','')]??field}: ${data.comparison==='lt'?'under':'up to'} ${data.minutes} min`;
  if(field==='commute_mode'&&Array.isArray(value))return `${label}: ${modesText(value,true)}`;
  if(field==='pets')return value?'Yes':'No';
  if(field==='max_bedrooms')return `At most ${value} bedrooms`;
  if(field==='max_bathrooms')return `At most ${value} bathrooms`;
  if(field==='private_bathroom')return value?'Own bathroom needed':'Own bathroom not required';
  if(field==='shared_occupancy_limit')return `At most ${data.max_people} people sharing (${data.count_basis==='total_occupants'?'including you':'not including you'})`;
  if(field==='destination')return `${label}: ${String(data.address??'place to be confirmed')}`;
  if(field==='budget_cap'||field==='ideal_budget')return `${label}: ${money(typeof data.amount==='number'?data.amount:null,String(data.currency??'USD'))} / month (${data.basis==='monthly_total'?'rent plus required fees':'rent only'})`;
  if(field==='layout')return [Array.isArray(data.accepted)&&data.accepted.length?`Would consider ${data.accepted.map(x=>choicesEn[String(x)]??'other').join(', ')}`:'',Array.isArray(data.excluded)&&data.excluded.length?`Not ${data.excluded.map(x=>choicesEn[String(x)]??'other').join(', ')}`:''].filter(Boolean).join('; ');
  if(field==='move_in')return `Move-in: ${moveInText(data,true)}`;
  if(field==='ideal_commute'||field==='commute_cap')return `${label}: ${value} min`;
  if(field==='occupants')return `Room for ${value} people`;
  if(field==='lease_months')return `Lease: ${value} months`;
  if(field==='preferred_areas'&&Array.isArray(value))return `Areas to look in: ${value.map(String).join(', ')}`;
  if(field==='rent_split'){const v=object(value);const m:Record<string,string>={equal:'Split evenly',by_room_size:'By bedroom size',by_income:'By income',fixed_shares:'Fixed shares',other:'Other'};return `Rent split: ${m[String(v.method)]??String(v.method)}${v.note?` (${String(v.note)})`:''}`;}
  if(typeof value==='boolean')return `${label}: ${value?'needed or allowed':'not needed or not allowed'}`;
  if(typeof value==='string')return `${label}: ${choicesEn[value]??value}`;
  if(field==='priorities'&&Array.isArray(value))return value.map(item=>{const p=object(item);return `${labelsEn[String(p.higher)]??'One goal'} over ${labelsEn[String(p.lower)]??'another'}`;}).join('; ');
  if(field==='concessions'&&Array.isArray(value))return value.map(item=>{const p=object(item);return `If ${labelsEn[String(p.if_field)]??'a condition'} is ${p.equals?'met':'not met'}, relax ${labelsEn[String(p.relax_field)]??'a soft goal'} by up to ${p.extra} ${p.currency??'min'}`;}).join('; ');
  return `${label} needs another look`;
}
/** The user's typed reply accepts the open "Shall I note these down?" draft: its first sentence is a
    plain yes, with no "but" or change in it. Later sentences may add new details for the next turn. */
export function acceptsDraft(text:string):boolean {
  const first=(text.trim().split(/[.!?。！？\n]/u)[0]??'').trim().toLowerCase();
  if(/\b(but|however|except|change|instead|not)\b|但|不过|除了|改|不对|不是|不用/u.test(first))return false;
  return /^(yes|yeah|yep|sure|ok(ay)?|correct|right|exactly|that('s| is| sounds) (right|correct|good)|sounds (good|right)|looks (good|right)|note (them|it)|是的?|对的?|没错|可以|好的?|行|嗯)(?=$|[\s,，、!！])/u.test(first);
}

export function readableAnswer(text:string):string {
  // Replies follow the user's language, so the fixed fallback text does too.
  const zh=/[\u3400-\u9fff]/u.test(text);
  if(/agent_step_budget|agent_tool_budget|agent_token_budget|agent_deadline/.test(text))return zh?'上一轮未完成全部分析。已有需求草稿保留在下方，可以先核对；系统不会自动重试。':'The last turn did not finish its analysis. The draft requirements are kept below for you to check; nothing is retried automatically.';
  if(/^\s*[\[{]/.test(text)||/```(?:json)?/i.test(text))return zh?'请核对下方的需求摘要和证据卡片。':'Please check the requirement summary and evidence cards below.';
  return text;
}
export function links(value:unknown):{title:string;url:string}[]{return objects(value).flatMap(item=>{const url=String(item.url??'');return /^https?:\/\//i.test(url)?[{title:String(item.title??item.source_id??'View source'),url}]:[];});}
