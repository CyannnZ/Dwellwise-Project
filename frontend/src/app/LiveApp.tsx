import {ProfilePage, SiteHeader} from './Account';
import {useEffect,useRef,useState} from 'react';
import {Icon} from '../components/Icon';
import UnitedStatesMap from '../features/chapters/UnitedStatesMap';
import HistoryList from '../features/chapters/HistoryList';
import CityPicker from '../features/chapters/CityPicker';
import ConnectedChat from '../features/chapters/ConnectedChat';
import {api,ApiError,openWorkspace,type Schema} from '../api/client';
import {newChapter,readRoute,routeHash} from '../features/chapters/previewStore';
import type {Profile,Route} from '../features/chapters/types';
function fromIdentity(value: Schema['IdentityView']): Profile {
  const p=value.profile;
  return {id:p.id,email:p.email!,name:p.display_name,fullName:p.full_name,gender:p.gender,currentLocation:p.current_location,avatar:p.avatar};
}
export default function LiveApp() {
  const [profile,setProfile]=useState<Profile|null>(null);const [projects,setProjects]=useState<Schema['Project'][]>([]);
  const [workspace,setWorkspace]=useState<Schema['Workspace']>();const [loading,setLoading]=useState(false);const generation=useRef(0);
  const deletedProjects=useRef(new Set<string>());
  const [identityLoading,setIdentityLoading]=useState(true);
  const [route,setRoute]=useState<Route>(readRoute);
  const [city,setCity]=useState('');const [email,setEmail]=useState('');const [name,setName]=useState('');
  const [login,setLogin]=useState(false);
  const [hovered,setHovered]=useState<string>();const [notice,setNotice]=useState('');
  const chapters=projects.filter(p=>p.status==='active').map(p=>({...newChapter('device'),id:p.id,title:p.title,updatedAt:p.updated_at,ownerId:profile?.id??'',city:p.city,state:p.state,mapPoint:p.map_point as {x:number;y:number}})).sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt));
  const protectedPage=['new','history','chat','profile'].includes(route.page);
  const page=protectedPage&&!profile?'signin':route.page;
  const chapter=route.page==='chat'?chapters.find(item=>item.id===route.id):undefined;
  useEffect(()=>{const handler=()=>{setRoute(readRoute());};window.addEventListener('hashchange',handler);return()=>window.removeEventListener('hashchange',handler);},[]);
  useEffect(()=>{let current=true;api<Schema['IdentityView']>('/identity').then(value=>{if(current&&value.profile.email)setProfile(fromIdentity(value));}).catch(e=>{if(current&&!(e instanceof ApiError&&e.status===401))error(e);}).finally(()=>{if(current)setIdentityLoading(false);});return()=>{current=false;};},[]);
  function error(e:unknown){setNotice(e instanceof Error?e.message:'Something went wrong. Please try again.');}
  useEffect(()=>{let current=true;if(profile)api<Schema['Project'][]>('/projects').then(value=>{if(current)setProjects(value.filter(project=>!deletedProjects.current.has(project.id)));}).catch(e=>{if(current){if(e instanceof ApiError&&e.status===401)setProjects([]);else error(e);}});return()=>{current=false;};},[profile,page]);
  useEffect(()=>{const ticket=++generation.current;if(page!=='chat'||route.page!=='chat'){setWorkspace(undefined);setLoading(false);return;}
    setLoading(true);setWorkspace(undefined);openWorkspace(route.id).then(value=>{if(ticket===generation.current){setWorkspace(value);if(value.restoration_notice)setNotice(value.restoration_notice);}}).catch(e=>{if(ticket===generation.current)error(e);}).finally(()=>{if(ticket===generation.current)setLoading(false);});return()=>{generation.current++;};
  },[page,route.page==='chat'?route.id:'']);
  function navigate(next:Route){setRoute(next);location.hash=routeHash(next);setNotice('');}
  function gated(next:Route){if(profile)navigate(next);else{setLogin(false);navigate({page:'signin'});}}
  async function signIn(){
    const normalized=email.trim().toLowerCase();if(loading||!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalized))return;
    setLoading(true);try{const value=await api<Schema['IdentityView']>('/identity',{email:normalized,display_name:name.trim()||null});
      setProfile(fromIdentity(value));setProjects([]);setWorkspace(undefined);
      setEmail('');setName('');navigate({page:'home'});
    }catch(e){error(e);}finally{setLoading(false);}
  }
  async function saveProfile(p: Profile) {
    const value=await api<Schema['IdentityView']>('/identity/profile',{
      email:p.email,full_name:p.fullName,gender:p.gender,current_location:p.currentLocation,avatar:p.avatar
    },'PUT');
    setProfile(fromIdentity(value));
  }
  async function signOut(){try{await api('/identity',undefined,'DELETE');setProfile(null);setProjects([]);setWorkspace(undefined);setCity('');navigate({page:'home'});}catch(e){error(e);}}
  async function start(){if(!profile||city!=='New York'||loading)return;setLoading(true);try{const value=await api<Schema['Workspace']>('/projects',{title:'New York · New chapter',city_id:'new_york'});setProjects(current=>[value.project,...current]);navigate({page:'chat',id:value.project.id});}catch(e){error(e);}finally{setLoading(false);}}
  async function deleteChapter(id: string) {
    try {
      await api(`/projects/${encodeURIComponent(id)}`, undefined, 'DELETE');
    } catch (e) {
      if (!(e instanceof ApiError && e.payload.code === 'project_not_found')) throw e;
    }
    deletedProjects.current.add(id);
    setProjects(current=>current.filter(project=>project.id!==id));
  }
  const isChat=page==='chat'&&route.page==='chat'&&workspace?.project.id===route.id;
  return <div className={`dwellwise page-${page}`}>
    <SiteHeader key={page} profile={profile} city={page==='chat' ? chapter?.city ?? 'New York' : undefined} signingIn={page==='signin'}
      home={()=>navigate({page:'home'})} history={()=>navigate({page:'history'})} openProfile={()=>navigate({page:'profile'})}
      logout={()=>void signOut()} signIn={value=>{setLogin(value);navigate({page:'signin'});}}/>
    {identityLoading?<main className="connection-state" aria-busy="true"/>:page==='signin'?<main className="signup-page"><form className="signup-form" onSubmit={event=>{event.preventDefault();void signIn();}}>
      <p>Local demo only. Use a fictional address. Signing out ends access to this profile.</p><label className="visually-hidden" htmlFor="profile-name">ID name (optional)</label><input id="profile-name" className="field" placeholder="Enter your ID name" autoComplete="nickname" maxLength={80} value={name} onChange={e=>setName(e.target.value)}/>
      <label className="visually-hidden" htmlFor="profile-email">Email</label><input id="profile-email" className="field" type="email" required placeholder="Use a fictional email for this local demo" autoComplete="off" maxLength={254} value={email} onChange={e=>setEmail(e.target.value)}/>
      <button className="dw-button primary" disabled={loading||!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())}>{login?'Log in':'Sign up'}</button>
    </form></main>:page==='profile'&&profile?<ProfilePage profile={profile} save={saveProfile}/>:isChat?<ConnectedChat key={workspace.project.id} workspace={workspace} onNotice={setNotice}/>:page==='chat'?(loading||!notice?
      // Restoring: the chat layout with a loading indicator where the conversation will appear.
      <main className="chat-workspace connected-workspace panels-closed" aria-busy="true"><section className="conversation" aria-label="Conversation">
        <div className="message-scroll"><div className="messages"><div className="chat-message assistant"><span className="reply-loading" role="status" aria-label="Loading conversation"><i/><i/><i/></span></div></div></div></section></main>
      :<main className="connection-state"><p role="status">This chapter could not be opened. Please choose it again from History.</p><button className="dw-button secondary" onClick={()=>navigate({page:'history'})}>History</button></main>):<main className={`landing-layout ${page==='new'?'city-layout':''}`}>
      {page==='new'?<section className="chapter-start" aria-label="Start a new chapter"><CityPicker value={city} onChange={setCity}/><div className="start-actions"><button className="dw-button primary" disabled={city!=='New York'||loading} onClick={()=>void start()}>Start</button><button className="dw-button secondary subtle" onClick={()=>navigate({page:'home'})}>Back</button></div></section>:
        page==='history'?<section className="history-page" aria-label="History"><h1 className="eyebrow">HISTORY</h1>
          <HistoryList chapters={chapters} hovered={hovered} onHover={setHovered} onOpen={id=>navigate({page:'chat',id})} onDelete={deleteChapter}/>
          <button className="dw-button primary" onClick={()=>{setCity('');navigate({page:'new'});}}>New Chapter</button>
        </section>:<section className="hero"><p className="eyebrow">YOUR NEXT CHAPTER</p><h1>Where to<br/>next?</h1><div className="hero-actions"><button className="dw-button primary" onClick={()=>{setCity('');gated({page:'new'});}}>New Chapter</button><button className="dw-button secondary" onClick={()=>gated({page:'history'})}>History</button></div></section>}
      <UnitedStatesMap signedIn={!!profile} chapters={chapters} highlight={hovered} onOpen={id=>gated({page:'chat',id})} onCity={(_,value)=>{setCity(value);gated({page:'new'});}}/>
    </main>}
    {notice&&<div className="dw-notice" role="status"><span>{notice}</span><button className="icon-button" onClick={()=>setNotice('')} aria-label="Dismiss notification"><Icon name="close" size={18}/></button></div>}
  </div>;
}
