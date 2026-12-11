import {useEffect,useRef,useState} from 'react';
import {api,ApiError,requestId,type Schema,type Session} from '../../api/client';
import {streamTurn,type PreviewListing} from '../../api/stream';
import {ListingPreview} from './ListingPreview';
import MemoryList from './MemoryList';
import ChatWorkspace from './ChatWorkspace';
import {chapterFrom,evidenceProperties,evidenceUrls,interfaceLanguage,requirementsFor} from './connectedPresentation';
import type {Chapter,ChatMessage} from './types';
import RequirementEditor from '../requirements/RequirementEditor';
import AnswerText from '../agent/AnswerText';
import EvidenceCard from '../agent/EvidenceCard';
import ListingComparison from '../agent/ListingComparison';
import CommuteComparison from '../agent/CommuteComparison';
import {acceptsDraft,changeText,readableAnswer} from '../agent/presentation';
import DestinationChoices,{EarlyMap,startMap,type MapTicket,affirmativePurpose,type PlaceResult,type Purpose} from './DestinationChoices';

const emptyHistory:Schema['AgentHistory']={messages:[],tasks:[],has_earlier:false};
function ProgressText({text}:{text:string}){
  const label=text.replace(/(?:…+|\.{3,})$/u,'');
  return <span role="status">{label}{label!==text&&<span className="progress-dots" aria-hidden="true">...</span>}</span>;
}
/** The live status line: the current step with its animated trailing dots. */
function LiveStatus({text}:{text:string}){
  return <span className="live-status"><ProgressText text={text}/></span>;
}

export default function ConnectedChat({workspace,onNotice}:{workspace:Schema['Workspace'];onNotice:(message:string)=>void}){
  const project=workspace.project;const [session,setSession]=useState(workspace.session);
  const [history,setHistory]=useState(emptyHistory);const [chapter,setChapter]=useState(()=>chapterFrom(project,workspace.session,emptyHistory));
  // Loading history must never replay an external map request.
  const [earlyMap,setEarlyMap]=useState<MapTicket>();
  const ticket=useRef<MapTicket|undefined>(undefined);
  const [earlyMarkets,setEarlyMarkets]=useState<Schema['AdvisorEvidence'][]>([]);
  const [mapTask,setMapTask]=useState<string>();
  // The product's interface language is English (index.html lang="en"); replies follow the user.
  const uiEnglish=!interfaceLanguage().toLowerCase().startsWith('zh');
  const [outdated,setOutdated]=useState<string[]>([]);
  const [loading,setLoading]=useState(true);const [busy,setBusy]=useState(false);const [uncertain,setUncertain]=useState(false);
  const [streaming,setStreaming]=useState(false);
  const [preview,setPreview]=useState<PreviewListing[]>([]);
  const [draft,setDraft]=useState('');const [pending,setPending]=useState('');
  const [progress,setProgress]=useState('');
  const [stopping,setStopping]=useState(false);
  const stopRequested=useRef(false);
  const [sentImages,setSentImages]=useState<Schema['ImageAttachment'][]>([]);
  const [memory,setMemory]=useState<string|null>(null);
  const [memoryVersion,setMemoryVersion]=useState(0);
  const [picked,setPicked]=useState<{task:string;items:number[]}>({task:'',items:[]});
  const [answers,setAnswers]=useState<Record<string,number[]>>({});
  const liking=useRef(new Set<string>());
  const [edit,setEdit]=useState<string|null>(null);const [capabilities,setCapabilities]=useState<Schema['Capabilities']>();
  const [continuation,setContinuation]=useState<{text:string;version:number}|null>(null);
  const [correcting,setCorrecting]=useState<string|null>(null);
  const alive=useRef(true);const locked=useRef(false);const controller=useRef<AbortController|undefined>(undefined);const pendingTask=useRef<string|undefined>(undefined);
  const attached=useRef<Record<string,string[]>>({});
  // Only a reply in progress blocks sending. A background place search (kind place_watch) keeps
  // retrying a busy map provider while the user carries on, and posts its outcome to the chat.
  const running=history.tasks.some(task=>task.kind!=='place_watch'&&['pending','running'].includes(task.status));
  const watch=history.tasks.find(task=>task.kind==='place_watch'&&['pending','running'].includes(task.status));
  const watchStopped=history.tasks[0]?.kind==='place_watch'&&history.tasks[0].status==='interrupted'?history.tasks[0]:undefined;
  const disabled=loading||busy||uncertain||running;
  function error(e:unknown){if(!alive.current)return;if(e instanceof ApiError&&e.payload.session)update(e.payload.session as Session);onNotice(e instanceof Error?e.message:t('That did not go through.','操作暂未完成。'));}
  function update(next:Session){if(!alive.current)return;setSession(next);setChapter(current=>({...current,requirements:requirementsFor(next)}));}
  const expanded=useRef<Schema['AgentHistory']|undefined>(undefined);
  async function refresh(before?:string){
    const [page,state,saved]=await Promise.all([api<Schema['AgentHistory']>('/agent/history'+(before?'?before='+encodeURIComponent(before):''),undefined,undefined,project.id),api<Session>('/session',undefined,undefined,project.id),api<Schema['SavedListing'][]>(`/projects/${project.id}/wishlist`)]);
    if(!alive.current)return;
    let next=page;
    if(before||expanded.current){
      const older=before?page:expanded.current!;
      const newer=before?history:page;
      const ids=new Set(newer.messages.map(m=>m.request_id));
      const tasks=new Set(newer.tasks.map(task=>task.id));
      next={has_earlier:older.has_earlier,messages:[...older.messages.filter(m=>!ids.has(m.request_id)),...newer.messages],
        tasks:[...newer.tasks,...older.tasks.filter(task=>!tasks.has(task.id))]};
      expanded.current=next;
    }
    setHistory(next);setSession(state);
    const restored=chapterFrom(project,state,next);
    const properties=new Map(restored.properties.map(item=>[item.id,item]));
    for(const item of saved)for(const property of evidenceProperties(item.packet))if(!properties.has(property.id))properties.set(property.id,property);
    setChapter(current=>({...restored,properties:[...properties.values()],draft:current.draft,draftImages:current.draftImages,attachments:current.attachments,wishlist:saved.map(item=>item.listing_id),
      messages:restored.messages.map(message=>({...message,attachments:message.attachments?.length?message.attachments:attached.current[message.id]}))}));
    const currentTask=next.tasks.find(task=>task.id===pendingTask.current);
    // Cleared in the same render as the new history, so the live bubble never sits next to the saved reply.
    if(currentTask&&!['pending','running'].includes(currentTask.status)){setUncertain(false);setPending('');setDraft('');pendingTask.current=undefined;}
  }
  useEffect(()=>{alive.current=true;void refresh().catch(error).finally(()=>{if(alive.current)setLoading(false);});
    api<Schema['Capabilities']>('/capabilities').then(value=>{if(alive.current)setCapabilities(value);}).catch(error);
    return()=>{alive.current=false;controller.current?.abort();};
  },[]);
  useEffect(()=>{if(!running||busy)return;const timer=setTimeout(()=>void refresh().catch(error),4000);return()=>clearTimeout(timer);},[history,busy,running]);
  useEffect(()=>{if(!watch||busy||running)return;const timer=setTimeout(()=>void refresh().catch(error),10000);return()=>clearTimeout(timer);},[history,busy,running,watch?.id]);
  useEffect(()=>{
    if(!continuation||disabled||locked.current)return;
    setContinuation(null);
    if(continuation.version===session.document.version)void send(continuation.text);
  },[continuation,disabled,session.document.version]);
  async function send(text:string){
    if(disabled||locked.current)return;
    const last=history.tasks.find(task=>task.id===latestTask)?.result;
    const match=last?.evidence.find(packet=>packet.tool_name==='travel_find_destination')?.payload as PlaceResult|undefined;
    const candidates=(match?.places??[]).filter(place=>place.precise&&!place.simulated);
    if(match&&latestTask===history.messages.at(-1)?.task_id&&candidates.length===1&&correcting!==latestTask&&!chapter.draftImages?.length&&!chapter.attachments.length&&candidates[0].ref!==session.advisor_place_ref){
      const short=!last?.proposals.length&&!last?.reply.questions.some(q=>!last.reply.understanding?.some(item=>item.field==='destination'&&item.question===q))&&!(last?.reply.answer.match(/[?？]/g)?.length);
      const purpose=affirmativePurpose(text,match.purpose,short);
      if(purpose!==undefined){await choosePlace(candidates[0],purpose,text);return;}
    }
    const remember=text.trim().match(/^(?:请?记住[：:]?|remember[：:]?\s+)([\s\S]+)$/i);
    if(remember&&!chapter.draftImages?.length&&!chapter.attachments.length){setMemory(remember[1].trim());setChapter(current=>({...current,draft:''}));return;}
    if(!capabilities?.model){onNotice(t('The advisor is not configured or unavailable.','顾问服务尚未配置或不可用。'));return;}
    // A typed "yes" to the open "Shall I note these down?" draft is the same as clicking "Yes, note them";
    // the rest of the message then goes to the advisor as usual. The host still checks the draft.
    let version=session.document.version;
    const drafts=latestTask&&latestTask===history.messages.at(-1)?.task_id?(last?.proposals??[]).filter(proposal=>proposal.understanding?.length&&proposalOpen(latestTask,proposal,session.document)):[];
    if(drafts.length===1&&acceptsDraft(text)){
      try{
        const response=await api<Schema['UpdateView']>(`/agent/tasks/${latestTask}/confirm`,{state_version:version,proposal_ref:drafts[0].proposal_ref,confirmed:true},undefined,project.id);
        update(response.session);version=response.session.document.version;
        if(response.status==='clarification_required')onNotice(t('This one needs a bit more detail.','这项条件还需要进一步澄清。'));
      }catch(e){error(e);return;}
    }
    const selected=chapter.properties.filter(p=>chapter.attachments.includes(p.id));
    const references=selected.map(p=>`${p.title} · ${p.id}${p.sourceUrl?` · ${p.sourceUrl}`:''}${p.observedAt?` · observed ${p.observedAt}`:''}`).join('\n');
    const content=[text.trim()||(chapter.draftImages?.length?speak('Please look at these images.','请看这些图片。'):''),references?`Selected listings (saved observations; recheck current availability):\n${references}`:''].filter(Boolean).join('\n\n');
    if(!content)return;if(content.length>4000){onNotice(t('Your message and attached listings can be 4000 characters at most. Please shorten it.','消息与房源引用合计最多 4000 字，请缩短后发送。'));return;}
    pendingTask.current=undefined;stopRequested.current=false;setStopping(false);
    setPreview([]);
    setSentImages(chapter.draftImages??[]);setChapter(current=>({...current,draft:'',draftImages:[],attachments:[]}));
    const zh=!uiEnglish;
    setProgress(zh?'正在发送消息…':'Sending…');
    locked.current=true;setBusy(true);setStreaming(true);setUncertain(false);setMemory(null);setPending(content);setDraft('');setEdit(null);
    const connection=new AbortController();controller.current=connection;const timeout=setTimeout(()=>connection.abort(),240000);
    try{
      // The chapter title is set by the backend: city + the confirmed regular place.
      if(!alive.current||connection.signal.aborted)return;
      const result=await streamTurn({text:content,state_version:version,request_id:requestId(),image_ids:chapter.draftImages?.map(item=>item.id),listing_ids:chapter.attachments},project.id,event=>{
        if(!alive.current)return;if(event.type==='accepted'&&event.task_id){pendingTask.current=event.task_id;attached.current[event.task_id]=chapter.attachments;if(stopRequested.current)void cancelTask(event.task_id);}
        if(stopRequested.current)return;
        if(event.type==='listing_preview')setPreview(event.listings??[]);
        if(event.type==='destination_preview'&&event.place&&event.place.ref!==ticket.current?.place.ref){
          ticket.current=startMap(event.place,project.id,uiEnglish);
          setEarlyMap(ticket.current);
        }
        if(event.type==='market_preview'&&event.packet){
          const packet=event.packet;
          setEarlyMarkets(rows=>rows.some(item=>item.result_ref===packet.result_ref)?rows:[...rows,packet]);
        }
        // Each step replaces the line before it; a new step also clears any half-written text.
        if(event.message)setProgress(event.message);
        if(['model_started','tool_started'].includes(event.type))setDraft('');if(event.type==='answer_preview'&&event.text)setDraft(event.text);
      },connection.signal);
      if(!alive.current)return;if(result.session)update(result.session);setChapter(current=>({...current,draft:'',draftImages:[],attachments:[]}));
      setMapTask(result.task.id);
      await refresh();setPending('');setDraft('');setUncertain(['pending','running'].includes(result.task.status));
      if(result.task.status==='cancelled')onNotice(zh?'已停止回答。':'Stopped.');else if(result.task.status!=='completed')onNotice(zh?'本轮尚未完成，请查看保存的结果；不会自动重发模型请求。':'This turn did not finish. The saved result is shown; nothing is re-sent automatically.');
    }catch(e){if(alive.current){if(!pendingTask.current && e instanceof ApiError && e.status<500)setChapter(current=>({...current,draft:text,attachments:chapter.attachments,draftImages:chapter.draftImages}));const ambiguous=!(e instanceof ApiError&&[400,401,403,409,410,422,429].includes(e.status));setUncertain(ambiguous);error(connection.signal.aborted?new Error(zh?'连接已中断，请重新连接以读取任务状态。':'The connection dropped. Reconnect to read the task status.'):e);}}
    finally{clearTimeout(timeout);locked.current=false;if(alive.current){setPreview([]);setEarlyMap(undefined);setEarlyMarkets([]);setBusy(false);setStreaming(false);setStopping(false);}}
  }
  async function cancelTask(id:string){
    try{await api('/agent/stream',{action:'stop',task_id:id},'POST',project.id);if(!streaming)await refresh();}
    catch(e){if(alive.current){stopRequested.current=false;setStopping(false);error(e);}}
  }
  function stopAnswer(){
    if(stopRequested.current&&stopping)return;
    stopRequested.current=true;setStopping(true);
    setPreview([]);
    const id=pendingTask.current??history.tasks.find(task=>task.kind!=='place_watch'&&['pending','running'].includes(task.status))?.id;
    if(id)void cancelTask(id);
  }
  /** Conversation language: the user's latest message, else the browser language. */
  function userEnglish(){const last=history.messages.filter(message=>message.role==='user').at(-1)?.text;
    return last?!/[㐀-鿿]/u.test(last):!interfaceLanguage().toLowerCase().startsWith('zh');}
  /** Interface text (buttons, headings, status, notices): the interface language, English by default.
      Only words sent to the model on the user's behalf follow the conversation language (speak). */
  function t(english:string,chinese:string){return uiEnglish?english:chinese;}
  function speak(english:string,chinese:string){return userEnglish()?english:chinese;}
  /** The user's own click starts recommendations; the host checks readiness, the model cannot approve. */
  async function startRecommendations(){
    if(disabled||locked.current)return;
    const english=userEnglish();
    // Every click goes through the host (also after the first): it marks the next turn as the one that
    // searches current listings, without area statistics.
    try{update(await api<Session>('/agent/recommendation-approval',{state_version:session.document.version,confirmed:true},undefined,project.id));}
    catch(e){
      if(e instanceof ApiError&&e.status===409){
        void send(english?'I would like to start getting recommendations. What is still missing?':'我想开始看推荐，还差什么吗？');return;}
      error(e);return;
    }
    void send(english?'Please start recommending places based on my confirmed requirements. Only show results the search actually returned, with source and time; say clearly if there are none.'
      :'请根据已经确认的需求搜索并推荐房源。只展示实际查询返回的结果，注明来源与查询时间；没有当前结果时请明确说明。');
  }
  async function action(work:()=>Promise<void>){if(locked.current||disabled)return;locked.current=true;setBusy(true);try{await work();}catch(e){error(e);}finally{locked.current=false;if(alive.current)setBusy(false);}}
  async function like(id:string,source?:string){
    if(liking.current.has(id))return;liking.current.add(id);
    try{
      if(chapter.wishlist.includes(id))await api(`/projects/${project.id}/wishlist/${encodeURIComponent(id)}`,undefined,'DELETE');
      else{
        const task=history.tasks.find(item=>(!source||item.id===source)&&item.result?.evidence.some(packet=>evidenceProperties(packet).some(property=>property.id===id)));
        if(!task)throw new Error(t('Could not find where this listing came from. Search again, then save it.','暂时找不到这套房源的查询来源，请重新查询后收藏。'));
        await api(`/projects/${project.id}/wishlist`,{task_id:task.id,listing_id:id});
      }
      await refresh();
    }catch(e){error(e);}finally{liking.current.delete(id);}
  }
  async function upload(files:FileList){
    const incoming=Array.from(files);
    if(incoming.length+(chapter.draftImages?.length??0)>4){onNotice(t('Up to 4 images per message.','每条消息最多添加 4 张图片。'));return;}
    if(incoming.some(file=>file.size>5*1024*1024||!['image/png','image/jpeg','image/webp'].includes(file.type))){onNotice(t('Please use PNG, JPEG or WebP images under 5 MB.','请使用 5 MB 以内的 PNG、JPEG 或 WebP 图片。'));return;}
    await action(async()=>{
      for(const file of incoming){
        const data=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error(t('Could not read the image.','图片读取失败。')));reader.readAsDataURL(file);});
        const uploaded=await api<Schema['ImageAttachment']>(`/projects/${project.id}/images`,{filename:file.name,data});
        if(alive.current)setChapter(current=>({...current,draftImages:[...(current.draftImages??[]),uploaded]}));
      }
    });
  }
  async function saveMemory(scope:'project'|'user'){
    if(!memory)return;
    await action(async()=>{
      // The backend picks the category from the wording and refuses sensitive content.
      await api(`/projects/${project.id}/memory`,{scope,content:memory},undefined,project.id);
      setMemory(null);setChapter(current=>({...current,draft:''}));setMemoryVersion(value=>value+1);await refresh();
    });
  }
  function taskFor(message:ChatMessage){const original=history.messages.find(m=>m.request_id===message.id);return message.role==='assistant'?history.tasks.find(task=>task.id===original?.task_id):undefined;}
  const latestTask=history.messages.filter(message=>message.task_id).at(-1)?.task_id;
  /** Which options the user picked for a task: from this page's clicks, else matched against their next message. */
  function chosenFor(taskId:string,options:Schema['ReplyOption'][]){
    if(answers[taskId])return answers[taskId];
    let at=-1;history.messages.forEach((message,i)=>{if(message.task_id===taskId)at=i;});
    const next=history.messages.slice(at+1).find(message=>message.role==='user')?.text.trim();
    if(at<0||!next)return [];
    const exact=options.findIndex(option=>option.reply.trim()===next||option.label.trim()===next);
    if(exact>=0)return [exact];
    // A multi-select answer lists the labels in one sentence.
    return /^(Any of these works for me|这些都可以)/.test(next)?options.flatMap((option,i)=>next.includes(option.label)?[i]:[]):[];
  }
  /** A proposal is applied when the requirements already hold what it asked for. */
  function changeApplied(change:Schema['ProposedChange'],document:Session['document']){
    const slots=(document.requirements??{}) as Record<string,{status?:string;value?:unknown}>;
    const target:Record<string,string>={set:'active',explore:'active',withdraw:'withdrawn',skip:'skipped',uncertain:'uncertain'};
    const slot=slots[change.field];if(!slot||slot.status!==target[change.operation])return false;
    return !['set','explore'].includes(change.operation)||JSON.stringify(slot.value)===JSON.stringify(change.value);
  }
  function proposalApplied(proposal:Schema['ProposalView'],document:Session['document']){
    return proposal.changes.every(change=>changeApplied(change,document));
  }
  /** Everything the user said that is not in the requirements yet, newest draft first: one entry per
      field (a newer draft replaces an older value), so the sidebar can save it with one click. */
  function unsaved(document:Session['document']){
    const order=[...new Set(history.messages.map(message=>message.task_id).filter((id):id is string=>!!id))].reverse();
    const seen=new Set<string>();const items:{task:string;proposal:string;change:Schema['ProposedChange']}[]=[];
    for(const id of order){const result=history.tasks.find(task=>task.id===id)?.result;
      for(const proposal of result?.proposals??[]){
        // A saved draft is already in the requirements and later panel edits win over it; it still
        // marks its fields as answered so an older unsaved value is not offered again.
        const saved=!proposal.understanding?.length||!!result?.saved_proposals?.includes(proposal.proposal_ref);
        for(const change of proposal.changes){if(seen.has(change.field))continue;seen.add(change.field);
          if(!saved&&!changeApplied(change,document)&&!outdated.includes(`${id}|${change.field}`))items.push({task:id,proposal:proposal.proposal_ref,change});}}}
    return items;
  }
  async function saveUnsaved(items:ReturnType<typeof unsaved>){
    await action(async()=>{
      // One request per draft, each with only its own fields; drafts never share a field here.
      const groups=new Map<string,typeof items>();for(const item of items)groups.set(`${item.task}|${item.proposal}`,[...(groups.get(`${item.task}|${item.proposal}`)??[]),item]);
      let version=session.document.version;
      try{
        for(const group of groups.values()){
          try{
            const response=await api<Schema['UpdateView']>(`/agent/tasks/${group[0].task}/confirm`,{state_version:version,proposal_ref:group[0].proposal,confirmed:true,fields:group.map(item=>item.change.field)},undefined,project.id);
            update(response.session);version=response.session.document.version;
            if(response.status==='clarification_required')onNotice(t('One of these needs a bit more detail; tell the advisor in chat.','其中一项还需要补充说明，请在聊天里告诉顾问。'));
          }catch(e){
            // Changed in the sidebar since that reply: the older wording no longer applies, so stop offering it.
            if(e instanceof ApiError&&e.status===409){setOutdated(current=>[...current,...group.map(item=>`${item.task}|${item.change.field}`)]);onNotice(t('That item was changed since; it was left as it is now.','这项之后已经改过，保留现在的内容。'));}
            else throw e;
          }
        }
      }finally{await refresh();}
    });
  }
  /** One reply can ask for two confirmations (a place and a requirement draft). Each stays
      usable until done, and "please continue" waits until the reply has nothing left open. */
  function proposalOpen(taskId:string,proposal:Schema['ProposalView'],document:Session['document']){
    // Once the conversation has moved on to a newer reply, earlier drafts keep their text but lose their buttons.
    const saved=history.tasks.find(task=>task.id===taskId)?.result?.saved_proposals?.includes(proposal.proposal_ref);
    return !saved&&!proposalApplied(proposal,document)&&taskId===latestTask;
  }
  function openInLatest(document:Session['document'],placeRef:string|null|undefined,except?:'place'|'proposal'){
    const result=history.tasks.find(task=>task.id===latestTask)?.result;if(!result)return false;
    const location=result.evidence.find(packet=>packet.tool_name==='travel_find_destination')?.payload as PlaceResult|undefined;
    const placeOpen=except!=='place'&&!!location?.places?.some(place=>place.precise&&!place.simulated)&&!location.places.some(place=>place.ref===placeRef);
    const proposalsOpen=except!=='proposal'&&result.proposals.some(proposal=>proposalOpen(latestTask!,proposal,document));
    return placeOpen||proposalsOpen;
  }
  async function choosePlace(place:Schema['Place'],purpose:Purpose|null,reply:string){
    await action(async()=>{
      const next=await api<Session>('/agent/destination',{state_version:session.document.version,place_ref:place.ref,purpose,confirmed:true,reply_text:reply},undefined,project.id);
      setChapter(current=>({...current,draft:current.draft.trim()===reply.trim()?'':current.draft}));
      setCorrecting(null);update(next);await refresh();update(next);
      if(!openInLatest(next.document,next.advisor_place_ref,'place'))setContinuation({text:/[\u3400-\u9fff]/u.test(reply)?'地点已确认，请继续下一步。':'The location is confirmed. Please continue.',version:next.document.version});
    });
  }
  function extra(message:ChatMessage){const task=taskFor(message);const result=task?.result;if(!result)return null;
    const location=result.evidence.find(packet=>packet.tool_name==='travel_find_destination')?.payload as PlaceResult|undefined;
    // Broad places the user picks from count too: their cards replace the reply buttons.
    const hasMatch=location?.places?.some(place=>!place.simulated&&(place.precise||!!location.areas_only));
    // english: interface text; said: the conversation language, for words sent as the user's message.
    const english=uiEnglish;
    const said=!/[\u3400-\u9fff]/u.test(result.reply.answer);
    const placeQuestions=(result.reply.understanding??[]).filter(item=>item.field==='destination').map(item=>item.question);

    return <div className="connected-evidence">
      {/* The question lives in the answer text; only fill in when the answer asks nothing. */}
      {!/[?？]/u.test(result.reply.answer)&&result.reply.questions.filter(question=>!result.reply.answer.includes(question)&&!(hasMatch&&placeQuestions.includes(question))).slice(0,1).map((question,i)=><p key={`q${i}`}>{question}</p>)}
      {result.evidence.filter(packet=>['get_market_evidence','get_market_evidence_batch','query_market_comparison','compare_living_options','request_recommendations'].includes(packet.tool_name)).map(packet=><EvidenceCard key={packet.result_ref} packet={packet} english={english}/>)}
      <ListingComparison packets={result.evidence} english={english}/>
      <CommuteComparison packets={result.evidence} english={english}/>
      {location&&task&&<>
        {correcting===task.id&&task.id===latestTask?<p>{english?'What is the name or street address of the location you mean?':'你指的是哪个校区、楼名或街道地址？'}</p>:
          <DestinationChoices taskId={task.id} result={location} english={english} confirmedRef={session.advisor_place_ref} disabled={disabled}
            project={project.id} ticket={ticket.current} autoMap={task.id===mapTask} historical={task.id!==latestTask}
            onChoose={(place,kind,reply)=>void choosePlace(place,kind,reply)} onReply={reply=>void send(reply)}
            onCorrect={()=>{setCorrecting(task.id);void send(said?'No, that is not the location I mean. Please help me find the correct place.':'不是这个地点，请引导我查找正确的学校、校区或地址。');}}/>}
        {/* Handed to a background watch: the footer says so and the watch posts its own result. */}
        {task.id===latestTask&&location.status&&location.status!=='ok'&&!location.background_retry&&<p role="status">{location.status==='not_found'?t('No matching destination found.','没有找到匹配地点。'):location.status==='limit_reached'?t('Location search limit reached.','地点查询已达限额。'):t('Location search is unavailable.','地点查询暂时不可用。')}</p>}
        {task.id===latestTask&&location.status==='ok'&&!location.matched_query&&!location.places?.length&&session.document.requirements?.destination?.status!=='active'&&<p>{english?'This unconfirmed location expired. Send the place name or street address to look it up again.':'这个尚未确认的地点已过期。请发送地点名称或街道地址重新查找。'}</p>}
      </>}
      {!hasMatch&&!result.proposals.length&&task&&(()=>{
        const options=result.reply.options??[];if(!options.length)return null;
        // Earlier questions keep their buttons, disabled, with the answer the user gave highlighted.
        if(task.id!==latestTask||(answers[task.id]&&disabled)){const chosen=chosenFor(task.id,options);
          return <div className={`reply-options answered ${result.reply.multi_select?'multi':''}`} role="group" aria-label={english?'Your answer':'你的回答'}>
            {result.reply.multi_select&&<small>{english?'Pick all that apply':'可以多选'}</small>}
            {options.map((option,i)=><button key={i} aria-pressed={chosen.includes(i)} className={`dw-button small ${chosen.includes(i)?'primary chosen':'light'}`} disabled>{option.label}</button>)}</div>;}
        if(result.reply.multi_select)return <div className="reply-options multi" role="group" aria-label={english?'Pick all that apply':'可以多选'}>
          <small>{english?'Pick all that apply':'可以多选'}</small>
          {options.map((option,i)=>{const on=picked.task===task.id&&picked.items.includes(i);return <button key={i} aria-pressed={on} className={`dw-button small ${on?'primary':'light'}`} disabled={disabled}
            onClick={()=>setPicked(current=>{const items=current.task===task.id?current.items:[];return {task:task.id,items:items.includes(i)?items.filter(x=>x!==i):[...items,i]};})}>{option.label}</button>;})}
          <button className="dw-button small primary" disabled={disabled||picked.task!==task.id||!picked.items.length} onClick={()=>{
            const chosen=options.filter((_,i)=>picked.items.includes(i));setAnswers(current=>({...current,[task.id]:picked.items}));setPicked({task:'',items:[]});
            // One pick sends its own sentence; several are sent together in one message.
            void send(chosen.length===1?chosen[0].reply:said?`Any of these works for me: ${chosen.map(o=>o.label).join(', ')}.`:`这些都可以：${chosen.map(o=>o.label).join('、')}。`);}}>{english?'Done':'好了'}</button>
        </div>;
        return <div className="reply-options">{options.map((option,i)=>(option.action!=='start_recommendation'||(session.recommendation_ready&&!session.recommendation_approved))&&<button key={i} className={`dw-button small ${option.recommended?'primary':'light'}`} disabled={disabled}
          onClick={()=>{setAnswers(current=>({...current,[task.id]:[i]}));void(option.action==='start_recommendation'?startRecommendations():send(option.reply));}}>{option.label}</button>)}</div>;
      })()}
      {/* Saved requirements and memories are editable in the side panel. */}
      {result.proposals.filter(proposal=>!result.saved_proposals?.includes(proposal.proposal_ref)).map(proposal=>
        <div className="reply-question" key={proposal.proposal_ref}><p>{english?'Shall I note these down?':'我把这些条件记下来，可以吗？'}</p>{proposal.changes.map(change=><p key={change.field}>{changeText(change.field,change.value,change.operation,english)}{change.kind==='hard'?(english?' (a must)':'（必须满足）'):(english?' (flexible)':'（可以商量）')}</p>)}{task&&proposalOpen(task.id,proposal,session.document)&&<div className="reply-options"><button className="dw-button primary small" disabled={disabled||!proposal.understanding?.length} onClick={()=>void action(async()=>{const response=await api<Schema['UpdateView']>(`/agent/tasks/${task!.id}/confirm`,{state_version:session.document.version,proposal_ref:proposal.proposal_ref,confirmed:true},undefined,project.id);update(response.session);await refresh();if(response.status==='clarification_required')onNotice(english?'This one needs a bit more detail.':'这项条件还需要进一步澄清。');else if(!openInLatest(response.session.document,response.session.advisor_place_ref,'proposal')||task!.id!==latestTask)setContinuation({text:said?'Noted. Please continue.':'需求已确认，请继续下一步。',version:response.session.document.version});})}>{english?'Yes, note them':'是，按这些条件记下来'}</button><button className="dw-button light small" disabled={disabled} onClick={()=>{setChapter(current=>({...current,draft:said?'I want to change that: ':'我想修改刚才的条件：'}));document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Message"]')?.focus();}}>{english?'Change something':'我想修改'}</button></div>}</div>)}
    </div>;
  }
  // What the user said but has not saved yet: shown at the top of the sidebar, one click to save.
  const pendingItems=unsaved(session.document);
  const unsavedPanel=pendingItems.length?<section className="requirement-group unsaved-requirements" aria-label={t('Not saved yet','还没记下的条件')}>
    <h2>{t('Not saved yet','还没记下')}</h2>
    <ul>{pendingItems.map(item=><li key={`${item.task}|${item.change.field}`}>
      <span>{changeText(item.change.field,item.change.value,item.change.operation,uiEnglish)}{item.change.kind==='hard'?t(' (a must)','（必须满足）'):''}</span>
      <button className="text-link" disabled={disabled} onClick={()=>void saveUnsaved([item])}>{t('Save','记下')}</button></li>)}</ul>
    {pendingItems.length>1&&<button className="dw-button light small" disabled={disabled} onClick={()=>void saveUnsaved(pendingItems)}>{t('Save all','全部记下')}</button>}
  </section>:undefined;
  const editor=edit!==null?<div className="requirement-inline-editor"><RequirementEditor key={edit} compact inline initialField={edit} project={project.id} session={session} onUpdate={update} onError={error} onDone={()=>setEdit(null)} onCancel={()=>setEdit(null)} onBusy={value=>{locked.current=value;setBusy(value);}}/></div>:undefined;
  const footer=(loading||streaming||uncertain||running||memory||watch||watchStopped)?<div className="chat-controls">
    {watch&&!streaming&&<div className="place-watch" role="status"><span>{t('The map provider is busy. I am still checking in the background and will post the result here.','地图服务商繁忙，我在后台继续查询，有结果会发在这里。')}</span>
      <button className="text-link" disabled={busy} onClick={()=>void action(async()=>{await api('/agent/stream',{action:'stop',task_id:watch.id},'POST',project.id);await refresh();})}>{t('Stop','停止')}</button></div>}
    {watchStopped&&!watch&&!streaming&&<p role="status">{t('The background place search stopped because the service restarted. Send the place again to search for it.','服务重启，后台地点查询已停止。请再发一次地点。')}</p>}
    {memory&&(()=>{const en=uiEnglish;return <div className="reply-question"><p>{en?`Should I remember “${memory}” just for this project, or for your future projects too?`:`“${memory}”要只用于这个项目，还是也用于你之后的项目？`}</p><div className="reply-options"><button className="dw-button light small" disabled={disabled} onClick={()=>void saveMemory('project')}>{en?'This project':'仅当前项目'}</button><button className="dw-button light small" disabled={disabled} onClick={()=>void saveMemory('user')}>{en?'All projects':'所有项目'}</button><button className="dw-button light small" disabled={disabled} onClick={()=>setMemory(null)}>{en?'Don\'t save':'暂不保存'}</button></div></div>;})()}
    {loading&&<span className="reply-loading" role="status" aria-label="Loading"><i/><i/><i/></span>}
    {/* One live bubble: a single status line replaced in place by each step, then by the answer
        text as it streams. It disappears in the same render that the saved reply appears. */}
    {streaming&&pending&&<><div className="chat-message user">{sentImages.map(image=><img className="uploaded-image" key={image.id} src={image.url} alt={image.filename}/>)}{pending}</div><div className="chat-message assistant">
      {!stopping&&earlyMap&&<EarlyMap ticket={earlyMap} english={uiEnglish}/>}
      {!stopping&&earlyMarkets.length>0&&<div className="connected-evidence">{earlyMarkets.map(packet=><EvidenceCard key={packet.result_ref} packet={packet} english={uiEnglish}/>)}</div>}
      {!stopping&&preview.length>0&&<ListingPreview rows={preview} english={uiEnglish}/>}
      {draft&&!stopping?<>{/* The answer text arrives before the rest of the reply (options, saved
      requirements), so keep showing that the turn is still running under it. */}<AnswerText text={readableAnswer(draft)}/><LiveStatus text={t('Finishing the reply…','正在整理回复…')}/></>
      :<LiveStatus text={stopping?t('Stopping…','正在停止回答…'):progress}/>}</div></>}
    {!busy&&(uncertain||running)&&<p role="status">{t('This may still be running. Reconnecting only reads the saved result; nothing is sent to the model again.','任务可能仍在处理。恢复只读取保存的结果，不会重复调用模型。')}</p>}

    {uncertain&&<div className="chat-control-buttons"><button className="dw-button secondary" disabled={busy||loading} onClick={()=>{setLoading(true);void refresh().catch(error).finally(()=>{if(alive.current)setLoading(false);});}}>{t('Reconnect','重新连接')}</button>{!running&&<button className="dw-button secondary" onClick={()=>{setUncertain(false);setPending('');setDraft('');setChapter(current=>({...current,draft:'',attachments:[]}));}}>{t('Write a new message','另写消息')}</button>}</div>}

  </div>:null;
  function answerUrls(message:ChatMessage){
    const urls=evidenceUrls(taskFor(message)?.result?.evidence??[]);
    for(const property of message.matches??chapter.properties){
      if(property.sourceUrl && property.provenance==='dynamic_observation' && message.propertyIds?.includes(property.id))urls.delete(property.sourceUrl);
    }
    return urls;
  }
  return <ChatWorkspace chapter={chapter} onChange={setChapter} onNotice={onNotice} connected={{busy:disabled,earlier:history.has_earlier?()=>void action(()=>refresh(history.messages[0].request_id)):undefined,stop:streaming||running?stopAnswer:undefined,stopping,like:(id,source)=>void like(id,source),upload:files=>void upload(files),send:text=>void send(text),edit:setEdit,editorField:edit,editor,unsaved:unsavedPanel,memory:<MemoryList project={project.id} disabled={disabled} english={uiEnglish} version={memoryVersion+history.messages.length} onError={error}/>,extra,footer,urls:answerUrls}}/>;
}
