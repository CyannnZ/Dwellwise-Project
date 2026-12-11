import {ProfilePage, SiteHeader} from './Account';
import {useEffect,useState} from 'react';
import {Icon} from '../components/Icon';
import UnitedStatesMap from '../features/chapters/UnitedStatesMap';
import HistoryList from '../features/chapters/HistoryList';
import CityPicker from '../features/chapters/CityPicker';
import ChatWorkspace from '../features/chapters/ChatWorkspace';
import {newChapter,readPreview,readRoute,routeHash,savePreview} from '../features/chapters/previewStore';
import type {Chapter,PreviewSeed,Profile,Route} from '../features/chapters/types';

export default function App({preview,previewView}:{preview?:PreviewSeed;previewView?:string}) {
  const [state,setState]=useState(()=>readPreview(preview));
  const [route,setRoute]=useState<Route>(()=>preview&&['chat','wishlist','detail','closed'].includes(previewView??'')?{page:'chat',id:preview.chapters[0].id}:previewView==='profile'?{page:'profile'}:previewView==='history'?{page:'history'}:previewView==='new'?{page:'new'}:previewView==='signin'?{page:'signin'}:readRoute());
  const [city,setCity]=useState('');const [email,setEmail]=useState('');const [name,setName]=useState('');
  const [login,setLogin]=useState(false);
  const [hovered,setHovered]=useState<string>();const [notice,setNotice]=useState('');
  const [storageError,setStorageError]=useState(false);const [previewInfo,setPreviewInfo]=useState(false);
  const profile=state.profiles.find(item=>item.id===state.activeOwner);
  const chapters=state.chapters.filter(item=>item.ownerId===profile?.id).sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt));
  const protectedPage=['new','history','chat','profile'].includes(route.page);
  const page=protectedPage&&!profile?'signin':route.page;
  const chapter=route.page==='chat'?chapters.find(item=>item.id===route.id):undefined;
  useEffect(()=>{const handler=()=>{setRoute(readRoute());};window.addEventListener('hashchange',handler);return()=>window.removeEventListener('hashchange',handler);},[]);
  useEffect(()=>{if(!preview)setStorageError(!savePreview(state));},[state,preview]);
  useEffect(()=>{if(!notice)return;const timer=window.setTimeout(()=>setNotice(''),7000);return()=>clearTimeout(timer);},[notice]);
  function navigate(next:Route){setRoute(next);location.hash=routeHash(next);setNotice('');}
  function gated(next:Route){if(profile)navigate(next);else{setLogin(false);navigate({page:'signin'});}}
  function signIn(){
    const normalized=email.trim().toLowerCase();if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalized))return;
    const existing=state.profiles.find(item=>item.email===normalized);
    const next={...existing,id:existing?.id??crypto.randomUUID(),email:normalized,name:name.trim()||existing?.name||''};
    setState(current=>({...current,activeOwner:next.id,profiles:[...current.profiles.filter(item=>item.id!==next.id),next]}));
    setEmail('');setName('');navigate({page:'home'});
  }
  async function saveProfile(p: Profile) {
    const normalized=p.email.trim().toLowerCase();
    if(state.profiles.some(other=>other.id!==p.id && other.email===normalized))throw new Error('This email already belongs to another account.');
    setState(current=>({...current,profiles:current.profiles.map(other=>other.id===p.id?{...p,email:normalized}:other)}));
  }
  function start(){if(!profile||city!=='New York')return;const next=newChapter(profile.id);setState(current=>({...current,chapters:[next,...current.chapters]}));navigate({page:'chat',id:next.id});}
  function update(next:Chapter){if(next.ownerId!==profile?.id)return;setState(current=>({...current,chapters:current.chapters.map(item=>item.id===next.id&&item.ownerId===profile.id?next:item)}));}
  function deleteChapter(id: string) {
    setState(current=>({...current, chapters:current.chapters.filter(chapter=>chapter.id!==id || chapter.ownerId!==current.activeOwner)}));
  }
  const isChat=page==='chat'&&!!chapter;
  return <div className={`dwellwise page-${page}`}>
    <SiteHeader key={page} profile={profile} city={isChat ? chapter?.city ?? 'New York' : undefined} signingIn={page==='signin'}
      home={()=>navigate({page:'home'})} history={()=>navigate({page:'history'})} openProfile={()=>navigate({page:'profile'})}
      logout={()=>{setState(current=>({...current,activeOwner:null}));setCity('');navigate({page:'home'});}} signIn={value=>{setLogin(value);navigate({page:'signin'});}}/>
    {page==='signin'?<main className="signup-page"><form className="signup-form" onSubmit={event=>{event.preventDefault();signIn();}}>
      <label className="visually-hidden" htmlFor="profile-name">ID name (optional)</label><input id="profile-name" className="field" placeholder="Enter your ID name" autoComplete="nickname" maxLength={80} value={name} onChange={e=>setName(e.target.value)}/>
      <label className="visually-hidden" htmlFor="profile-email">Email</label><input id="profile-email" className="field" type="email" required placeholder="Enter your email" autoComplete="email" maxLength={254} value={email} onChange={e=>setEmail(e.target.value)}/>
      <button className="dw-button primary" disabled={!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())}>{login?'Log in':'Sign up'}</button>
    </form></main>:page==='profile'&&profile?<ProfilePage profile={profile} save={saveProfile}/>:isChat?<ChatWorkspace key={`${profile!.id}:${chapter.id}`} chapter={chapter} onChange={update} initialPanel={previewView} onNotice={setNotice}/>:<main className={`landing-layout ${page==='new'?'city-layout':''}`}>
      {page==='new'?<section className="chapter-start" aria-label="Start a new chapter"><CityPicker value={city} onChange={setCity}/><div className="start-actions"><button className="dw-button primary" disabled={city!=='New York'} onClick={start}>Start</button><button className="dw-button secondary subtle" onClick={()=>navigate({page:'home'})}>Back</button></div></section>:
        page==='history'||page==='chat'?<section className="history-page" aria-label="History"><h1 className="eyebrow">HISTORY</h1>
          <HistoryList chapters={chapters} hovered={hovered} onHover={setHovered} onOpen={id=>navigate({page:'chat',id})} onDelete={deleteChapter}/>
          <button className="dw-button primary" onClick={()=>{setCity('');navigate({page:'new'});}}>New Chapter</button>
        </section>:<section className="hero"><p className="eyebrow">YOUR NEXT CHAPTER</p><h1>Where to<br/>next?</h1><div className="hero-actions"><button className="dw-button primary" onClick={()=>{setCity('');gated({page:'new'});}}>New Chapter</button><button className="dw-button secondary" onClick={()=>gated({page:'history'})}>History</button></div></section>}
      <UnitedStatesMap signedIn={!!profile} chapters={chapters} highlight={hovered} onOpen={id=>gated({page:'chat',id})} onCity={(_,value)=>{setCity(value);gated({page:'new'});}}/>
    </main>}
    <button className="preview-label" onClick={()=>setPreviewInfo(!previewInfo)} aria-expanded={previewInfo}>{preview?'Design preview · sample data':'Frontend preview'}</button>
    {previewInfo&&<aside className="preview-info"><button className="icon-button" onClick={()=>setPreviewInfo(false)} aria-label="Close preview information"><Icon name="close" size={18}/></button><strong>Frontend preview</strong><p>Email entry, chapters and messages are for trying the interface in this tab. This preview is not connected to account authentication, the advisor or private project storage.</p>{preview&&<p>Properties and requirements shown here are Figma design examples, not current rental listings.</p>}</aside>}
    {storageError&&<div className="storage-notice" role="status">Browser storage is unavailable. This preview will reset when you reload.</div>}
    {notice&&<div className="dw-notice" role="status"><span>{notice}</span><button className="icon-button" onClick={()=>setNotice('')} aria-label="Dismiss notification"><Icon name="close" size={18}/></button></div>}
  </div>;
}
