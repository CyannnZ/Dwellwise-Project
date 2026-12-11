import {useEffect, useRef, useState} from 'react';
import type {Profile} from '../features/chapters/types';

export function Avatar({profile}: {profile: Profile}) {
  return profile.avatar ? <img src={profile.avatar} alt="" /> : <>{Array.from(profile.name || profile.email)[0]?.toUpperCase()}</>;
}

export function SiteHeader({profile, city, signingIn, home, history, openProfile, logout, signIn}: {
  profile?: Profile | null; city?: string; signingIn: boolean;
  home(): void; history(): void; openProfile(): void; logout(): void; signIn(login: boolean): void;
}) {
  const [open, setOpen] = useState(false);
  const account = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: PointerEvent) => {if (!account.current?.contains(e.target as Node)) setOpen(false);};
    const escape = (e: KeyboardEvent) => {if (e.key === 'Escape') setOpen(false);};
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', escape);
    return () => {document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', escape);};
  }, []);
  return <header className={'dw-header' + (city ? ' chat-header' : '')}>
    <div className="dw-header-inner">
      <button className="dw-brand" onClick={home} aria-label="DwellWise home"><img src="/assets/design/dwellwise-logo.svg" alt=""/></button>
      {city && <button className="chapter-city" onClick={history} title="Open chapter history">{city}</button>}
      {!signingIn && (profile ? <div className="account" ref={account}>
        <button className="avatar" aria-label="Account menu" aria-expanded={open} onClick={()=>setOpen(!open)}><Avatar profile={profile}/></button>
        {open && <div className="account-menu">
          <button onClick={()=>{setOpen(false);openProfile();}}>Profile</button>
          <button onClick={()=>{setOpen(false);logout();}}>Log out</button>
        </div>}
      </div> : <nav className="auth-actions" aria-label="Account">
        <button className="dw-button text" onClick={()=>signIn(true)}>Log in</button>
        <button className="dw-button primary" onClick={()=>signIn(false)}>Sign up</button>
      </nav>)}
    </div>
  </header>;
}

async function avatarImage(file: File) {
  if (!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size > 5*1024*1024)
    throw new Error('Choose a PNG, JPEG or WebP image up to 5 MB.');
  const image = await createImageBitmap(file);
  try {
    const size = Math.min(image.width, image.height);
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = Math.min(256, size);
    const ctx = canvas.getContext('2d')!;
    ctx.fillStyle = '#fff';
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(image,(image.width-size)/2,(image.height-size)/2,size,size,0,0,canvas.width,canvas.height);
    return canvas.toDataURL('image/jpeg',0.9);
  } finally {image.close();}
}

export function ProfilePage({profile, save}: {profile: Profile; save(value: Profile): Promise<void>}) {
  const [draft,setDraft] = useState(profile);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const picker = useRef<HTMLInputElement>(null);
  const fields = [
    ['fullName','Full name','Enter your full name',100], ['email','Email','Enter your email address',254],
    ['gender','Gender','Enter your gender',80], ['currentLocation','Current location','City, country',160],
  ] as const;
  return <main className="profile-page">
    <button className="avatar profile-avatar" aria-label="Upload profile photo" onClick={()=>picker.current?.click()} disabled={busy}><Avatar profile={draft}/></button>
    <input hidden ref={picker} type="file" accept="image/png,image/jpeg,image/webp" onChange={async e=>{
      const file=e.target.files?.[0]; e.target.value=''; if (!file) return;
      setBusy(true); setMessage('');
      try {const avatar=await avatarImage(file);setDraft(current=>({...current,avatar}));}
      catch(error){setMessage(error instanceof Error ? error.message : 'Unable to read image.');}
      finally {setBusy(false);}
    }}/>
    <h1>{profile.fullName || profile.name || profile.email.split('@')[0]}</h1><p>Manage your personal information.</p>
    <form onSubmit={async e=>{
      e.preventDefault();setBusy(true);setMessage('');
      try {await save(draft);setMessage('Changes saved.');}
      catch(error){setMessage(error instanceof Error ? error.message : 'Unable to save changes.');}
      finally {setBusy(false);}
    }}>
      {fields.map(([key,label,placeholder,limit])=><label key={key}>{label}
        <input value={draft[key] || ''} type={key==='email'?'email':'text'} required={key==='email'} maxLength={limit} placeholder={placeholder} disabled={busy}
          onChange={e=>{setDraft({...draft,[key]:e.target.value});setMessage('');}}/>
      </label>)}
      <button className="dw-button primary" disabled={busy}>Save changes</button>
      {message && <p role="status">{message}</p>}
    </form>
  </main>;
}
