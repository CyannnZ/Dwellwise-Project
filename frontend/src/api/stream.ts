import {ApiError,reopenProject,sessionExpired,uiText,type Schema} from './client';

export type StreamView={task:Schema['AgentTask'];session:Schema['SessionView']|null};
export type PreviewListing={title:string;domain:string;url:string;listed_rent:number|null;bedrooms:number|null;observed_at:string};
export type PreviewPlace=Pick<Schema['Place'],'ref'|'label'|'provider'|'input_postcode'|'attributions'>;
export type AgentEvent={type:string;place?:PreviewPlace;packet?:Schema['AdvisorEvidence'];message?:string;task_id?:string;tool_name?:string;text?:string;validated?:boolean;view?:StreamView;listings?:PreviewListing[]};
const base=import.meta.env.VITE_API_BASE_URL||'/api/v1';

export async function streamTurn(body:{text:string;state_version:number;request_id:string;image_ids?:string[];listing_ids?:string[]},project:string,onEvent:(event:AgentEvent)=>void,signal:AbortSignal):Promise<StreamView>{
  const send=()=>fetch(base+'/agent/stream',{method:'POST',credentials:'include',signal,
    headers:{'Content-Type':'application/json','X-Dwellwise-Project':project},body:JSON.stringify(body)});
  let response=await send();
  // Refused before the turn started (the session expired): reopen the saved project and send once more.
  if(await sessionExpired(response)&&await reopenProject(project))response=await send();
  if(!response.ok){let error:Record<string,unknown>;try{error=await response.json();}catch{error={message:uiText('The advisor connection is unavailable.','顾问连接暂不可用。')};}throw new ApiError(response.status,error);}
  if(!response.body)throw new ApiError(502,{message:uiText('The advisor returned nothing. Reconnect to read the same request.','顾问连接没有返回数据，请读取同一请求状态。')});
  const reader=response.body.getReader();const decoder=new TextDecoder();let buffer='';let result:StreamView|undefined;
  try{
    while(true){
      const chunk=await reader.read();buffer+=decoder.decode(chunk.value,{stream:!chunk.done});
      buffer=buffer.replace(/\r\n/g,'\n');
      let boundary:number;
      while((boundary=buffer.indexOf('\n\n'))>=0){
        const frame=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);
        const data=frame.split('\n').filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n');
        if(!data)continue;
        let event:AgentEvent;try{event=JSON.parse(data);}catch{throw new ApiError(502,{message:uiText('Progress arrived in an unexpected format. Reconnect to read the saved state.','顾问进度格式异常，请读取保存状态。')});}
        if(event.type==='failure')throw new ApiError(503,{message:event.message??uiText('The task status is unavailable right now.','任务状态暂不可读取。')});
        onEvent(event);if(event.type==='result'&&event.view)result=event.view;
      }
      if(chunk.done)break;
    }
  }finally{reader.releaseLock();}
  if(!result)throw new ApiError(502,{message:uiText('The connection dropped; the task may still be running. Reconnecting will not call the model again.','连接中断，任务可能仍在处理。读取同一请求不会重复调用模型。')});
  return result;
}
