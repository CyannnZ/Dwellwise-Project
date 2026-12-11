import {useEffect,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {Icon} from '../../components/Icon';
import {uiText} from '../../api/client';
import AnswerText from '../agent/AnswerText';
import type {Chapter,ChatMessage} from './types';
import {requirementGroups} from './types';
import {PropertyDetail,PropertyPhoto,PropertyRow,Wishlist} from './PropertyCards';

type Props={chapter:Chapter;onChange:(chapter:Chapter)=>void;initialPanel?:string;onNotice:(message:string)=>void;
  connected?:{busy:boolean;earlier?:()=>void;memory?:ReactNode;stop?:()=>void;stopping?:boolean;send:(text:string)=>void;like?:(id:string,source?:string)=>void;upload?:(files:FileList)=>void;edit:(field:string)=>void;editorField?:string|null;editor?:ReactNode;unsaved?:ReactNode;extra:(message:ChatMessage)=>ReactNode;footer:ReactNode;urls:(message:ChatMessage)=>ReadonlySet<string>}};
export default function ChatWorkspace({chapter,onChange,initialPanel,onNotice,connected}:Props) {
  const [panel,setPanel]=useState<'requirements'|'wishlist'|null>(initialPanel==='wishlist'?'wishlist':initialPanel==='chat'?'requirements':null);
  const [detail,setDetail]=useState<string|Chapter['properties'][number]|null>(initialPanel==='detail'?chapter.properties[0]?.id??null:null);
  const [attachmentsOpen,setAttachmentsOpen]=useState(false);
  const textarea=useRef<HTMLTextAreaElement>(null);const scroll=useRef<HTMLDivElement>(null);
  const fileInput=useRef<HTMLInputElement>(null);
  const anchor=useRef<{element:HTMLElement;top:number}|null>(null);
  const userCount=useRef(-1);const spacer=useRef<HTMLDivElement>(null);
  const property=typeof detail==='string'?chapter.properties.find(item=>item.id===detail):detail;
  const wishlist=chapter.properties.filter(item=>chapter.wishlist.includes(item.id));
  function togglePanel(next:'requirements'|'wishlist'){setDetail(null);setPanel(current=>!property&&current===next?null:next);}
  function update(patch:Partial<Chapter>){onChange({...chapter,...patch,updatedAt:new Date().toISOString()});}
  function attach(id:string){if(chapter.attachments.length>=10){onNotice(uiText('Up to 10 listings; compare 2–5 at a time.','最多添加 10 套房源；每轮结构化比较选择 2–5 套。'));return;}if(!chapter.attachments.includes(id))update({attachments:[...chapter.attachments,id]});setAttachmentsOpen(false);textarea.current?.focus();}
  function like(id:string,source?:string){if(connected?.like){connected.like(id,source);return;}update({wishlist:chapter.wishlist.includes(id)?chapter.wishlist.filter(item=>item!==id):[...chapter.wishlist,id]});}
  function send(){
    if(connected){if(!connected.busy)connected.send(chapter.draft);return;}
    const text=chapter.draft.trim();if(!text&&!chapter.attachments.length)return;
    update({messages:[...chapter.messages,{id:crypto.randomUUID(),role:'user',text,attachments:chapter.attachments}],
      draft:'',attachments:[],title:chapter.messages.some(item=>item.role==='user')?chapter.title:`New York · ${(text||'Apartment comparison').slice(0,64)}`});
    onNotice('Message saved in this preview. Advisor responses will be available after API integration.');
    textarea.current?.focus();
  }
  // After a message is sent it moves to the top of the view and the reply grows below it.
  // The spacer leaves just enough room for that while the reply is still short.
  useLayoutEffect(()=>{
    const box=scroll.current;if(!box)return;
    const users=box.querySelectorAll<HTMLElement>('.chat-message.user');const last=users[users.length-1];
    const gap=16;
    const top=last?last.getBoundingClientRect().top-box.getBoundingClientRect().top+box.scrollTop-gap:0;
    if(spacer.current){const current=spacer.current.offsetHeight;
      const tail=box.scrollHeight-current-top;spacer.current.style.height=`${last?Math.max(0,box.clientHeight-tail):0}px`;}
    // Opening a chat (history just loaded) starts at the end; later sends scroll smoothly.
    if(anchor.current&&!connected?.busy){
      const {element,top}=anchor.current;anchor.current=null;
      if(element.isConnected)box.scrollTop+=element.getBoundingClientRect().top-top;
    }else if(!last){/* Only the greeting: stay at the top. */}
    else if(userCount.current<=0)box.scrollTo({top:box.scrollHeight,behavior:'instant'});
    else if(!anchor.current&&users.length>userCount.current&&last)box.scrollTo({top,behavior:'smooth'});
    userCount.current=users.length;
  });
  useEffect(()=>{if(['wishlist','closed'].includes(initialPanel??''))scroll.current?.scrollTo({top:scroll.current.scrollHeight,behavior:'instant'});},[initialPanel]);
  return <main className={`chat-workspace ${connected?'connected-workspace':''} ${property||panel?'panel-open':'panels-closed'}`}>
    <nav className="chapter-rail" aria-label="Chapter panels">
      <button className="icon-button" aria-label={panel==='requirements'&&!property?'Close requirements':'Open requirements'} aria-pressed={panel==='requirements'&&!property} onClick={()=>togglePanel('requirements')}><Icon name="clipboard" size={20}/></button>
      <button className="icon-button" aria-label={panel==='wishlist'&&!property?'Close wishlist':'Open wishlist'} aria-pressed={panel==='wishlist'&&!property} onClick={()=>togglePanel('wishlist')}><Icon name="heart" size={20}/></button>
    </nav>
    <section className="conversation" aria-label="Conversation">
      <div className="message-scroll" ref={scroll}><div className="messages">
        {connected?.earlier&&<button className="text-link" disabled={connected.busy} onClick={()=>{
          const element=scroll.current?.querySelector<HTMLElement>('.chat-message');
          if(element)anchor.current={element,top:element.getBoundingClientRect().top};
          connected.earlier?.();
        }}>{uiText('Show earlier messages','查看更早的消息')}</button>}
        {chapter.messages.map(message=><div key={message.id} className={`chat-message ${message.role}`}>
          {!!message.images?.length&&<div className="message-attachments">{message.images.map(item=><a key={item.id} href={item.url} target="_blank" rel="noreferrer"><img className="uploaded-image" src={item.url} alt={item.filename}/></a>)}</div>}
          {!!message.attachments?.length&&<div className="message-attachments">{message.attachments.map(id=>{const item=chapter.properties.find(p=>p.id===id);return item&&<button className="photo-open" key={id} onClick={()=>setDetail(id)} aria-label={`View ${item.title}`}><PropertyPhoto property={item} variant="attachment"/></button>;})}</div>}
          {message.text&&<AnswerText text={message.text} allowedUrls={connected?.urls(message)}/>}
          {!connected&&message.referenceMap&&<div className="design-location-reference"><div className="design-location-map"><span>NYU · New York, NY (design example)</span></div><div className="reply-options"><button className="dw-button primary small" onClick={()=>onNotice('Location confirmed in this design preview.')}>Yes</button><button className="dw-button light small" onClick={()=>{update({draft:'I mean a different location.'});textarea.current?.focus();}}>No</button></div></div>}
          {!!message.propertyIds?.length&&<div className="recommendation-list">{message.propertyIds.map(id=>{const item=(message.matches??chapter.properties).find(p=>p.id===id);return item&&<PropertyRow key={id} property={item} liked={chapter.wishlist.includes(id)} onLike={()=>like(id,message.taskId)} onOpen={()=>setDetail(item)}/>;})}</div>}
          {connected?.extra(message)}
        </div>)}
        {connected?.footer}
        <div ref={spacer} className="turn-spacer" aria-hidden="true"/>
      </div></div>
      <div className="composer-wrap">
        <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp" multiple hidden aria-label="Upload images" onChange={e=>{if(e.target.files)connected?.upload?.(e.target.files);e.target.value='';}}/>
        {attachmentsOpen&&<div className="attach-menu"><strong>Add a saved apartment</strong>{wishlist.length?wishlist.map(item=><button key={item.id} disabled={chapter.attachments.includes(item.id)} onClick={()=>attach(item.id)}>{item.title}<Icon name="plus" size={18}/></button>):<p>Save a recommendation with the heart first.</p>}</div>}
        <div className="composer-surface"><div className={`composer-box ${chapter.draftImages?.length||chapter.attachments.length?'has-attachments':''}`}>
          {/* Attachments sit inside the message box, above the text line, as small removable cards. */}
          {!!(chapter.draftImages?.length||chapter.attachments.length)&&<div className="draft-attachments" aria-label="Attachments">
            {chapter.draftImages?.map(item=><div className="draft-attachment image-only" key={item.id}><img className="uploaded-image" src={item.url} alt={item.filename}/>
              <button type="button" className="attachment-remove" aria-label={`Remove image ${item.filename}`} onClick={()=>update({draftImages:chapter.draftImages?.filter(image=>image.id!==item.id)})}><Icon name="close" size={12}/></button></div>)}
            {chapter.attachments.map(id=>{const item=chapter.properties.find(p=>p.id===id);return item&&<div className="draft-attachment" key={id} title={item.title}>
              <PropertyPhoto property={item} variant="attachment"/>
              <span className="attachment-text"><strong>{item.title}</strong><small>{item.currentListing?.rent??item.summary}</small></span>
              <button type="button" className="attachment-remove" aria-label={`Remove attachment ${item.title}`} onClick={()=>update({attachments:chapter.attachments.filter(p=>p!==id)})}><Icon name="close" size={12}/></button></div>;})}
          </div>}
          <form className="composer" onSubmit={event=>{event.preventDefault();send();}}>
          <button type="button" className="composer-plus" aria-label={connected?.upload?'Attach images':'Attach saved apartment'} disabled={connected?.busy} aria-expanded={connected?.upload?undefined:attachmentsOpen} onClick={()=>connected?.upload?fileInput.current?.click():setAttachmentsOpen(!attachmentsOpen)}><img src="/assets/design/plus.svg" alt=""/></button>
          <textarea ref={textarea} rows={1} aria-label="Message" placeholder="Match better?" value={chapter.draft} maxLength={12000} onChange={event=>update({draft:event.target.value})}
            disabled={connected?.busy} onKeyDown={event=>{if(event.key==='Escape')setAttachmentsOpen(false);if(event.key==='Enter'&&!event.shiftKey&&!event.nativeEvent.isComposing){event.preventDefault();send();}}}/>
          {connected?.stop ? <button type="button" className="icon-button send-message stop-message" aria-label={uiText('Stop','停止回答')} title={uiText('Stop','停止回答')} disabled={connected.stopping} onClick={connected.stop}><Icon name="square" size={20}/></button> : <button type="submit" className="icon-button send-message" aria-label="Send message" disabled={connected?.busy||(!chapter.draft.trim()&&!chapter.attachments.length&&!chapter.draftImages?.length)}><Icon name="arrow-up" size={28}/></button>}
        </form></div></div>
      </div>
    </section>
    {(property||panel)&&<aside className="chapter-sidebar" aria-label="Chapter information">
      {property?<PropertyDetail property={property} onClose={()=>setDetail(null)} onAttach={()=>attach(property.id)} attached={chapter.attachments.includes(property.id)}/>:panel==='wishlist'?<Wishlist properties={wishlist} attachments={chapter.attachments} onAttach={attach} onOpen={setDetail} onClose={()=>setPanel(null)}/>:<section className="requirements-panel" aria-label="Requirements">
        <h1>REQUIREMENTS</h1>
        <div className="requirement-scroll">
          {connected?.unsaved}
          {requirementGroups(chapter.requirements,!connected).filter(group=>group.rows.length).map(group=>
            <section className="requirement-group" key={group.label}>
              <h2>{group.label}</h2>
              <dl>{group.rows.map(row=>{
                const field=row.field??row.id;
                const editing=connected?.editorField===field;
                return <div key={row.id} className={editing?'editing-requirement':undefined}>
                  <dt>{row.label}</dt>
                  <dd>
                    {editing?connected.editor:connected?
                      <button type="button" className="requirement-value" data-empty={!row.value} disabled={connected.busy}
                        aria-label={`Edit ${row.label}`} onClick={()=>connected.edit(field)}>
                        <span>{row.value??'Undecided'}</span>
                        <span className="sidebar-action"><Icon name="pencil" size={16}/></span>
                      </button>:row.value??'Undecided'}
                    {row.kind==='hard'&&!row.confirmed&&row.value&&<small>Needs confirmation</small>}
                  </dd>
                </div>;
              })}</dl>
            </section>)}
          {connected?.memory}
        </div>
      </section>}
    </aside>}
  </main>;
}
