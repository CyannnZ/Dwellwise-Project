import {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ApiError} from '../api/client';
import {Icon} from '../components/Icon';
import {adminApi} from './api';
import Monitor from './Monitor';
import Evaluations from './Evaluations';
import Debug from './Debug';
import '../styles.css';
import '../app/theme.css';
import '../app/entry.css';
import './admin.css';

type Status={configured:boolean;authenticated:boolean};
type Tab='monitor'|'evals'|'debug';
const tabs:Record<Tab,{label:string;icon:string;intro:string}>={
  monitor:{label:'Run monitor',icon:'chart',intro:'Latency, usage, cost and error breakdown for models, tools and tasks.'},
  evals:{label:'Evaluations',icon:'check',intro:'Offline regressions, real-model acceptance checks, development cases and blind reviews.'},
  debug:{label:'Tool debugging',icon:'sliders',intro:'Try the market, sample and commute tools in a separate debug session without affecting user projects.'},
};

function Admin() {
  const [status,setStatus]=useState<Status|null>(null);
  const [password,setPassword]=useState('');
  const [notice,setNotice]=useState('');
  const [busy,setBusy]=useState(false);
  const [tab,setTab]=useState<Tab>('monitor');

  function onError(error:unknown) {
    if(error instanceof ApiError&&error.payload.code==='admin_required')setStatus({configured:true,authenticated:false});
    setNotice(error instanceof Error?error.message:'The action did not complete.');
  }

  useEffect(()=>{void adminApi<Status>('/session').then(setStatus).catch(onError);},[]);
  async function login(event:React.FormEvent) {
    event.preventDefault();
    setBusy(true);setNotice('');
    try{setStatus(await adminApi<Status>('/session',{password}));}
    catch(error){onError(error);}
    finally{setBusy(false);setPassword('');}
  }

  if(!status?.authenticated) return <main className="admin-login-wrap">
    {status?.configured?<form className="panel admin-login" onSubmit={login}>
      <div className="brand"><span className="brand-symbol"><Icon name="chart" size={20}/></span><span>Dwellwise<small>Local admin console</small></span></div>
      <h1>Admin sign-in</h1>
      {notice&&<p role="alert" className="error-banner">{notice}</p>}
      <label>Admin password<input type="password" autoComplete="current-password" maxLength={256} required
        value={password} onChange={event=>setPassword(event.target.value)}/></label>
      <button className="button primary" disabled={busy}>Sign in</button>
      <p className="small muted">Loopback access only; a user identity cannot read monitoring or evaluation data.</p>
    </form>:status?<p className="notice">No admin password is configured. Set it in the root .env on this machine and restart the service.</p>
    :notice?<p role="alert" className="error-banner">{notice}</p>:<p role="status">Connecting to the local admin console…</p>}
  </main>;

  return <div className="admin-shell">
    <aside className="rail">
      <div className="brand"><span className="brand-symbol"><Icon name="chart" size={20}/></span><span>Dwellwise<small>Local admin console</small></span></div>
      <nav aria-label="Admin navigation" className="rail-nav">
        {(Object.keys(tabs) as Tab[]).map(key=><button key={key} type="button" aria-current={tab===key?'page':undefined}
          onClick={()=>{setTab(key);setNotice('');}}><Icon name={tabs[key].icon} size={18}/>{tabs[key].label}</button>)}
      </nav>
      <div className="rail-status"><button className="button secondary" onClick={()=>void adminApi<Status>('/session',undefined,'DELETE').then(setStatus).catch(onError)}>Sign out</button></div>
    </aside>
    <main className="admin-stage">
      <header><div><h1>{tabs[tab].label}</h1><p>{tabs[tab].intro}</p></div></header>
      {notice&&<p role="alert" className="error-banner">{notice}</p>}
      {tab==='monitor'&&<Monitor onError={onError}/>}
      {tab==='evals'&&<Evaluations onError={onError}/>}
      {tab==='debug'&&<Debug onError={onError}/>}
    </main>
  </div>;
}

createRoot(document.getElementById('root')!).render(<Admin/>);
