import {useEffect, useRef, useState} from 'react';
import {api, requestId, type Schema, type Session, ApiError, uiText} from '../../api/client';
import {Icon} from '../../components/Icon';

export const fieldLabels: Record<string, string> = {
  pets:'Pets',commute_transit:'Transit',commute_walk:'Walk',commute_drive:'Drive',commute_bicycle:'Bike',
  private_bathroom:'Private bathroom',max_bedrooms:'Bedroom limit',max_bathrooms:'Bathroom limit',shared_occupancy_limit:'Housemate limit',destination:'Commute destination', has_car:'Has a car', commute_mode:'Travel mode', occupants:'Occupants',
  living_arrangement:'Household', rental_scope:'Whole place / shared', layout:'Layout', ideal_budget:'Target rent',
  budget_cap:'Rent limit', ideal_commute:'Target commute', commute_cap:'Commute limit', move_in:'Move-in',
  lease_months:'Lease length (months)', laundry_in_unit:'In-unit laundry', laundry_available:'Laundry', elevator:'Elevator',
  cats_allowed:'Cats allowed', dogs_allowed:'Dogs allowed', parking:'Parking', air_conditioning:'Air conditioning', accessible:'Accessibility',
  priorities:'Priorities between soft goals', concessions:'Conditional flexibility',
};
export const facilities = ['private_bathroom','laundry_in_unit','laundry_available','elevator','cats_allowed','dogs_allowed','parking','air_conditioning','accessible'];
const enumOptions: Record<string, Record<string, string>> = {
  has_car:{yes:'Has a car', no:'No car'}, commute_mode:{transit:'Transit',walk:'Walk',bicycle:'Bike',drive:'Drive',compare:'Not sure yet, keep comparing'},
  living_arrangement:{alone:'Alone',partner:'With a partner',family:'With family',roommates:'With roommates'},
  rental_scope:{whole_unit:'Whole place',shared:'Shared / private room',either:'Either'},
};
const layouts = {studio:'Studio', one_bedroom:'1 bedroom', two_bedroom:'2 bedrooms', three_plus:'3+ bedrooms'};

function Choice({label,value,onChange,options}: {label:string;value:string;onChange:(v:string)=>void; options:Record<string,string>}) {
  return <label>{label}<select aria-label={label} value={value} onChange={e=>onChange(e.target.value)}><option value="">Choose (not decided yet)</option>{Object.entries(options).map(([key,text])=><option key={key} value={key}>{text}</option>)}</select></label>;
}

export default function RequirementEditor({session,onUpdate,onError,initialField='',compact=false,project,onBusy,inline=false,onDone,onCancel}: {session:Session;onUpdate:(s:Session)=>void;onError:(e:unknown)=>void;initialField?:string;compact?:boolean;project?:string;onBusy?:(busy:boolean)=>void;inline?:boolean;onDone?:()=>void;onCancel?:()=>void}) {
  const form=useRef<HTMLFormElement>(null);
  const [cards,setCards] = useState<Schema['ConditionCard'][]>([]);
  const [field,setField] = useState(''); const [operation,setOperation] = useState('set');
  const [kind,setKind] = useState('soft'); const [value,setValue] = useState(''); const [currency,setCurrency] = useState('');
  const [basis,setBasis] = useState(''); const [extra,setExtra] = useState(''); const [second,setSecond] = useState('');
  const [accepted,setAccepted] = useState<string[]>([]); const [excluded,setExcluded] = useState<string[]>([]);
  const [confirmed,setConfirmed] = useState(false); const [resolves,setResolves] = useState(false);
  const [message,setMessage] = useState(''); const [busy,setBusy] = useState(false); const [note,setNote] = useState('');
  useEffect(()=>{api<Schema['CardsView']>('/requirements/cards').then(r=>setCards(r.cards)).catch(onError);},[]);
  useEffect(()=>{if(initialField)choose(initialField);},[initialField]);
  useEffect(()=>{if(inline&&field){const input=form.current?.querySelector<HTMLInputElement|HTMLSelectElement>('input,select');input?.focus();if(input instanceof HTMLInputElement&&input.type==='text')input.select();}},[inline,field]);
  const card = cards.find(c=>c.field===field);
  function choose(name:string) {
    setField(name); setOperation(name==='exploration_selection'?'explore':'set'); setConfirmed(false); setNote('');
    const requirements = session.document.requirements;
    const slot = requirements?.[name as keyof NonNullable<typeof requirements>];
    const current = slot?.status==='active' ? slot.value : null;
    const data = current && typeof current==='object' ? current as Record<string,unknown> : {};
    setKind(name==='budget_cap'||name==='commute_cap'?'hard':slot?.status==='active'?(slot.kind??'soft'):'soft');
    setValue(current == null ? '' : typeof current==='object' ? String(data.amount ?? data.address ?? '') : String(current));
    setCurrency(String(data.currency ?? '')); setBasis(String(data.basis ?? '')); setSecond(String(data.purpose ?? '')); setExtra('');if(name==='shared_occupancy_limit'){setValue(String(data.max_people??''));setSecond(String(data.count_basis??''));}
    setAccepted((data.accepted as string[] | undefined) ?? []); setExcluded((data.excluded as string[] | undefined) ?? []);
    if(name.startsWith('custom:')){setValue(String(data.description??''));setSecond(String(data.label??''));}
    if(['commute_transit','commute_walk','commute_drive','commute_bicycle'].includes(name)){setValue(String(data.minutes??''));setSecond(String(data.comparison??'lt'));}
    if (name==='move_in') setValue(String(data.text ?? (data.earliest ? (data.earliest===data.latest ? data.earliest : `${data.earliest} – ${data.latest}`) : '')));
  }
  async function run(body: unknown,path:string) {
    setBusy(true);onBusy?.(true); setNote('');
    try {
      const result=await api<Schema['UpdateView']>(path,body,undefined,project);
      onUpdate(result.session);
      setNote(result.status==='clarification_required'?'Not applied yet. Please resolve the clarification below.':'Requirements saved; related candidates and comparisons need to be regenerated.');
      if (['applied','noop','duplicate'].includes(result.status)) {setConfirmed(false); setMessage('');onDone?.();}
    } catch(e) {
      if (e instanceof ApiError && 'session' in e.payload) onUpdate(e.payload.session as Session);
      onError(e);
    } finally {setBusy(false);onBusy?.(false);}
  }
  function submit(e:React.FormEvent) {
    e.preventDefault();
    if(busy)return;
    if (!inline&&!confirmed) {setNote('Please confirm this change explicitly.'); return;}
    let parsed: unknown = value;
    if(field.startsWith('custom:'))parsed={label:second,description:value};
    else if(['commute_transit','commute_walk','commute_drive','commute_bicycle'].includes(field))parsed={minutes:Number(value),comparison:second};
    else if(field==='pets')parsed=value==='true'?true:value==='false'?false:null;
    else if (['ideal_budget','budget_cap'].includes(field)) parsed={amount:Number(value),currency,basis};
    else if (field==='destination') parsed={address:value.trim(),purpose:second || null};
    else if (facilities.includes(field)) parsed=value==='true'?true:value==='false'?false:null;
    else if (['occupants','lease_months','ideal_commute','commute_cap','max_bedrooms','max_bathrooms'].includes(field)) parsed=value===''?null:Number(value);
    else if (field==='shared_occupancy_limit') parsed={max_people:Number(value),count_basis:second};
    else if (field==='layout') parsed={accepted,excluded};
    // In the user's own words ("around March"); no dates are guessed from it here.
    else if (field==='move_in') parsed={text:value.trim()};
    else if (field==='priorities') parsed=[{higher:value,lower:second}];
    else if (field==='concessions') parsed=[{if_field:value,equals:second==='true',relax_field:basis,extra:Number(extra),currency:basis==='ideal_budget'?currency:null}];
    const setting=operation==='set'||operation==='explore';
    void run({request_id:requestId(),expected_version:session.document.version,field,operation,
      value:setting?parsed:null,kind:setting?kind:'unknown',confirmed:setting,explicit_change:true,resolves_pending:resolves},'/requirements/cards');
  }
  const editable = Object.fromEntries(Object.entries(fieldLabels));
  const softFields=Object.fromEntries(Object.entries(fieldLabels).filter(([key])=>!['budget_cap','commute_cap','priorities','concessions'].includes(key)));
  const isSet = operation==='set';
  return <section className="requirements-editor">
    {!compact&&<div className="section-heading"><div><span className="eyebrow">YOUR PREFERENCES</span><h2>Work out what you need, one step at a time</h2></div><Icon name="sliders"/></div>}
    {!inline&&<p className="muted">There are no default answers. Confirm one item at a time, or leave things unknown.</p>}
    {!compact&&<div className="requirement-summary" aria-label="Confirmed requirements">{session.summary.length?session.summary.map((text,i)=><span className="summary-chip" key={i}>{text}</span>):<p>No personal conditions set yet</p>}</div>}
    <form ref={form} onSubmit={submit} onKeyDown={e=>{if(inline&&e.key==='Escape'&&!busy){e.preventDefault();onCancel?.();}}}>
      {!inline&&<Choice label="What do you want to set?" value={field} onChange={choose} options={editable}/>}
      {field&&<>
        {!inline&&<label>Action<select aria-label="Requirement action" value={operation} onChange={e=>{setOperation(e.target.value);setConfirmed(false);}}>
          <option value="set">Set / change explicitly</option><option value="uncertain">Not sure yet</option><option value="skip">Skip</option><option value="withdraw">Remove this requirement</option>
        </select></label>}
        {isSet&&<>
          {field.startsWith('custom:')?<label>{second}<input value={value} onChange={e=>setValue(e.target.value)} maxLength={500} required/></label>:['commute_transit','commute_walk','commute_drive','commute_bicycle'].includes(field)?<><Choice label="Time limit" value={second} onChange={setSecond} options={{lt:'Under',lte:'Up to'}}/><label>Minutes<input type="number" min="1" max="240" value={value} onChange={e=>setValue(e.target.value)} required/></label></>:field==='pets'?<Choice label="Pets" value={value} onChange={setValue} options={{true:'Yes',false:'No'}}/>:field==='destination'?<label><span className={inline?'visually-hidden':undefined}>Destination address</span><input value={value} onChange={e=>setValue(e.target.value)} aria-label="Destination address" maxLength={240} placeholder="Place name or address" title="Enter to save, Esc to cancel" required disabled={busy}/></label>:
          field in enumOptions?<Choice label={fieldLabels[field]} value={value} onChange={setValue} options={enumOptions[field]}/>:
          facilities.includes(field)?<Choice label="Amenity or permission" value={value} onChange={setValue} options={field==='private_bathroom'?{true:'Own bathroom needed',false:'Own bathroom not required'}:{true:'Needed / allowed',false:'Not needed / not allowed'}}/>:
          field==='shared_occupancy_limit'?<><label>Maximum people sharing<input type="number" min="1" max="30" step="1" value={value} onChange={e=>setValue(e.target.value)} required/></label><Choice label="Does the number include you?" value={second} onChange={setSecond} options={{total_occupants:'Total including you',other_housemates:'Other housemates, not including you'}}/></>:
          field==='layout'?<div className="layout-choices">{(['accepted','excluded'] as const).map(group=><fieldset key={group}><legend>{group==='accepted'?'Would consider':'Not acceptable'}</legend>{Object.entries(layouts).map(([key,text])=><label className="check" key={key}><input type="checkbox" checked={(group==='accepted'?accepted:excluded).includes(key)} onChange={e=>{const update=group==='accepted'?setAccepted:setExcluded;update(prev=>e.target.checked?[...prev,key]:prev.filter(v=>v!==key));}}/>{text}</label>)}</fieldset>)}</div>:
          field==='move_in'?<label><span className={inline?'visually-hidden':undefined}>When do you want to move in?</span><input value={value} onChange={e=>setValue(e.target.value)} aria-label="When do you want to move in?" maxLength={80} placeholder={uiText('e.g. around March, early summer 2027','例如：三月左右、2027 年初夏')} title="Enter to save, Esc to cancel" required disabled={busy}/></label>:
          field==='priorities'?<><Choice label="Higher-priority goal" value={value} onChange={setValue} options={softFields}/><Choice label="Lower-priority goal" value={second} onChange={setSecond} options={softFields}/></>:
          field==='concessions'?<><Choice label="When this amenity condition" value={value} onChange={setValue} options={Object.fromEntries(facilities.filter(k=>k!=='private_bathroom').map(k=>[k,fieldLabels[k]]))}/><Choice label="is" value={second} onChange={setSecond} options={{true:'Met / allowed',false:'Not met / not allowed'}}/><Choice label="Which soft goal may flex" value={basis} onChange={setBasis} options={{ideal_budget:'Target rent',ideal_commute:'Target commute'}}/><label>Increase by at most<input type="number" min="0.01" step="any" value={extra} onChange={e=>setExtra(e.target.value)} required/></label></>:
          <label>{['ideal_budget','budget_cap'].includes(field)?'Amount':fieldLabels[field]}<input type="number" min={field==='max_bedrooms'?0:['occupants','lease_months'].includes(field)?1:0.01} step={['occupants','lease_months','max_bedrooms'].includes(field)?1:'any'} value={value} onChange={e=>setValue(e.target.value)} required/></label>}
          {(['ideal_budget','budget_cap'].includes(field)||(field==='concessions'&&basis==='ideal_budget'))&&<Choice label="Currency" value={currency} onChange={setCurrency} options={{USD:'US dollar (USD)',CAD:'Canadian dollar (CAD)',EUR:'Euro (EUR)',GBP:'Pound sterling (GBP)',CNY:'Chinese yuan (CNY)'}}/>}
          {['ideal_budget','budget_cap'].includes(field)&&<Choice label="Budget basis" value={basis} onChange={setBasis} options={{monthly_rent:'Rent only',monthly_total:'Rent plus required monthly fees'}}/>}
          {!inline&&<label>How firm<select value={kind} onChange={e=>setKind(e.target.value)}>{(card?.allowed_kinds??['soft']).map(k=><option key={k} value={k}>{k==='soft'?'Soft preference, flexible':k==='hard'?'Hard condition, must be met':'Just exploring'}</option>)}</select></label>}
        </>}
        {!inline&&<label className="check confirm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>I confirm submitting or explicitly changing this requirement</label>}
        {!!session.pending_issues.length&&<label className="check"><input type="checkbox" checked={resolves} onChange={e=>setResolves(e.target.checked)}/>This submission resolves the pending clarification</label>}
        {inline&&field==='destination'?null:inline?<div className="requirement-inline-actions"><button type="submit" disabled={busy}>{busy?'Saving…':'Save'}</button><button type="button" disabled={busy} onClick={onCancel}>Cancel</button></div>:<button className="button primary full" disabled={busy}>Confirm this requirement</button>}
      </>}
    </form>
    {note&&<p role="status" className="inline-note">{note}</p>}
    {!compact&&<details><summary>Change requirements with a short sentence</summary><form onSubmit={e=>{e.preventDefault();void run({request_id:requestId(),expected_version:session.document.version,text:message,resolves_pending:resolves},'/requirements/message');}}>
      <label>Short requirement<input value={message} onChange={e=>setMessage(e.target.value)} placeholder="For example: 预算最多$3000 (budget at most $3000)" maxLength={2000} required/></label>
      <p className="small muted">Only a limited set of short Chinese phrases is supported here; this is not a model conversation. Use the condition cards for anything more complex.</p>
      <button className="button secondary full" disabled={busy}>Submit short requirement</button>
    </form></details>}
    {!inline&&<div className="scope-note"><Icon name="info" size={18}/><p>Whole places and shared places can both be considered. Personal and whole-place budgets are never mixed, and the system never splits rent evenly by default; full split rules come later.</p></div>}
  </section>;
}
