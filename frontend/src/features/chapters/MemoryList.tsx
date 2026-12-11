import {useEffect,useState} from 'react';
import {api,type Schema} from '../../api/client';
import {Icon} from '../../components/Icon';

type Memory=Schema['Memory'];

/** Everything the advisor remembers for this chapter: view, edit, delete. Never shows other projects' memories. */
export default function MemoryList({project,english,disabled,version,onError}:{project:string;english:boolean;disabled:boolean;version:number;onError:(e:unknown)=>void}){
  const [items,setItems]=useState<Memory[]>([]);const [editing,setEditing]=useState<string|null>(null);const [draft,setDraft]=useState('');
  const [busy,setBusy]=useState(false);
  const t=(en:string,zh:string)=>english?en:zh;
  async function load(){setItems(await api<Memory[]>(`/memories?project_id=${encodeURIComponent(project)}`));}
  useEffect(()=>{
    let active=true;
    void api<Memory[]>(`/memories?project_id=${encodeURIComponent(project)}`).then(rows=>{if(active)setItems(rows);}).catch(e=>{if(active)onError(e);});
    return()=>{active=false;};
  },[project,version]);
  async function run(work:()=>Promise<unknown>){setBusy(true);try{await work();await load();}catch(e){onError(e);}finally{setBusy(false);}}
  if(!items.length)return null;
  const locked=disabled||busy;
  return <details className="memory-panel" open>
    <summary>{t('Memory','记忆')} <span className="memory-count">{items.length}</span></summary>
    <ul>{items.map(item=><li key={item.id}>
      {editing===item.id?<form onSubmit={e=>{e.preventDefault();void run(async()=>{await api(`/memories/${item.id}`,{expected_revision:item.revision,content:draft.trim(),confirmed:true},'PATCH');setEditing(null);});}}>
        <textarea aria-label={t('Edit memory','编辑记忆')} value={draft} maxLength={2000} onChange={e=>setDraft(e.target.value)}/>
        <div className="memory-actions"><button className="dw-button light small" disabled={locked||!draft.trim()}>{t('Save','保存')}</button><button type="button" className="dw-button light small" onClick={()=>setEditing(null)}>{t('Cancel','取消')}</button></div>
      </form>:<div className="memory-row">
        <p>{item.content}</p>
        <div className="memory-tools">
          <button type="button" className="sidebar-action" aria-label={t('Edit memory','编辑记忆')} title={item.scope==='user'?t('Edit memory for all projects','编辑所有项目的共享记忆'):t('Edit memory','编辑记忆')} disabled={locked} onClick={()=>{setEditing(item.id);setDraft(item.content);}}><Icon name="pencil" size={16}/></button>
          <button type="button" className="sidebar-action" aria-label={t('Delete memory','删除记忆')} title={item.scope==='user'?t('Delete memory for all projects','删除所有项目的共享记忆'):t('Delete memory','删除记忆')} disabled={locked} onClick={()=>void run(()=>api(`/memories/${item.id}?expected_revision=${item.revision}`,undefined,'DELETE'))}><Icon name="trash" size={16}/></button>
        </div>
      </div>}
    </li>)}</ul>
  </details>;
}
