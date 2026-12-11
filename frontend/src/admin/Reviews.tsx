import {useEffect,useState} from 'react';
import {adminApi} from './api';

type Label='A'|'B';
type Brief={id:string;review_id:string;is_demo:boolean;rated:boolean};
type Review={review_id:string;review_fingerprint:string;model_input:{user_input?:unknown};answers:Record<Label,string>;is_demo:boolean};
type Bundle={id:string;review:Review;rated:boolean;summary?:{choice:string;selected_variant:string|null;reason:string}|null};
const labels=['A','B'] as const;
const choiceLabels:Record<string,string>={A:'A is better',B:'B is better',tie:'About the same',neither:'Both are bad'};

export default function ReviewPanel({onError}:{onError:(error:unknown)=>void}) {
  const [reviews,setReviews]=useState<Brief[]>([]);
  const [selected,setSelected]=useState<Bundle|null>(null);
  const [packet,setPacket]=useState<File|null>(null);
  const [answers,setAnswers]=useState<File|null>(null);
  const [busy,setBusy]=useState(false);
  async function refresh(){setReviews(await adminApi<Brief[]>('/evals/reviews'));}
  useEffect(()=>{void refresh().catch(onError);},[]);

  async function perform(work:()=>Promise<void>){
    setBusy(true);
    try{await work();}
    catch(error){onError(error);}
    finally{setBusy(false);}
  }

  async function choose(path:string,body?:unknown){
    setSelected(await adminApi<Bundle>(path,body));
    await refresh();
  }

  async function rate(event:React.FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!selected)return;
    const form=new FormData(event.currentTarget);
    await perform(async()=>{
      await adminApi(`/evals/reviews/${selected.id}/rating`,{
        schema_version:'dwellwise.human_review.feedback.v2',review_id:selected.review.review_id,
        review_fingerprint:selected.review.review_fingerprint,choice:form.get('choice'),reason:form.get('reason'),
      });
      await choose(`/evals/reviews/${selected.id}`);
    });
  }

  return <section className="panel admin-card"><h2>Blind human A/B review</h2>
    <div className="admin-actions">
      <button className="button secondary" disabled={busy} onClick={()=>void perform(()=>choose('/evals/reviews/demo',{}))}>Open synthetic demo</button>
      <label>Existing reviews<select value={selected?.id??''} disabled={busy}
        onChange={event=>{const id=event.target.value;if(id)void perform(()=>choose(`/evals/reviews/${id}`));else setSelected(null);}}>
        <option value="">Choose</option>{reviews.map(row=><option key={row.id} value={row.id}>{row.review_id.slice(0,8)} · {row.rated?'rated':'to rate'}{row.is_demo?' · demo':''}</option>)}
      </select></label>
    </div>
    <form className="admin-actions" onSubmit={event=>{
      event.preventDefault();
      if(packet&&answers)void perform(async()=>choose('/evals/reviews',{packet:JSON.parse(await packet.text()),responses:JSON.parse(await answers.text())}));
    }}>
      <label>Generation packet JSON<input type="file" accept=".json,application/json" onChange={event=>setPacket(event.target.files?.[0]??null)}/></label>
      <label>Two answers JSON<input type="file" accept=".json,application/json" onChange={event=>setAnswers(event.target.files?.[0]??null)}/></label>
      <button className="button secondary" disabled={!packet||!answers||busy}>Import review</button>
    </form>
    {selected&&<>
      {selected.review.is_demo&&<p className="notice">Synthetic demo · hand-written answers</p>}
      <h3>Shared question</h3><pre>{typeof selected.review.model_input.user_input==='string'
        ?selected.review.model_input.user_input:JSON.stringify(selected.review.model_input.user_input,null,2)}</pre>
      <div className="admin-review-grid">{labels.map(label=><article key={label}><strong>Answer {label}</strong><pre>{selected.review.answers[label]}</pre></article>)}</div>
      {selected.rated?<p>Saved · chose {choiceLabels[selected.summary?.choice??'']??selected.summary?.choice}{selected.summary?.selected_variant&&` · version ${selected.summary.selected_variant}`}{selected.summary?.reason&&<><br/>Reason: {selected.summary.reason}</>}</p>
        : <form key={selected.id} onSubmit={rate} className="ab-form">
          <fieldset className="ab-choice"><legend>Which is better?</legend>
            {Object.entries(choiceLabels).map(([value,label])=><label key={value} className="check"><input type="radio" name="choice" value={value} required/>{label}</label>)}
          </fieldset>
          <label>Reason<textarea name="reason" required maxLength={8000} placeholder="Explain why in a sentence or two"/></label>
          <button className="button primary" disabled={busy}>Save</button>
        </form>}
    </>}
  </section>;
}
