import {afterEach,describe,it,expect,vi} from 'vitest';
import {streamTurn,type AgentEvent} from './stream';

afterEach(()=>vi.unstubAllGlobals());
describe('advisor streaming connection',()=>{
  it('delivers the first batch before the connection returns the final result',async()=>{
    let stream!:ReadableStreamDefaultController<Uint8Array>;
    const body=new ReadableStream<Uint8Array>({start(controller){stream=controller;}});
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(body)));
    const frames:AgentEvent[]=[];
    const pending=streamTurn({text:'search',state_version:0,request_id:'preview'},'project-one',
      event=>frames.push(event),new AbortController().signal);
    stream.enqueue(new TextEncoder().encode('data: {"type":"listing_preview","listings":[{"title":"Studio"}]}\n\n'));
    await vi.waitFor(()=>expect(frames[0]?.listings?.[0].title).toBe('Studio'));
    stream.enqueue(new TextEncoder().encode('data: {"type":"result","view":{"task":{"status":"completed"},"session":null}}\n\n'));
    stream.close();
    expect((await pending).task.status).toBe('completed');
    expect(frames.map(frame=>frame.type)).toEqual(['listing_preview','result']);
  });
  it('decodes split UTF-8 characters and SSE frames without exposing JSON',async()=>{
    const payload=': keepalive\r\n\r\ndata: '+JSON.stringify({type:'answer_preview',text:'你好',validated:false})+'\r\n\r\ndata: '+JSON.stringify({type:'result',view:{task:{id:'task-one',status:'completed'},session:null}})+'\n\n';
    const bytes=new TextEncoder().encode(payload);
    const body=new ReadableStream<Uint8Array>({start(controller){for(const byte of bytes)controller.enqueue(new Uint8Array([byte]));controller.close();}});
    const fetcher=vi.fn().mockResolvedValue(new Response(body,{headers:{'content-type':'text/event-stream'}}));vi.stubGlobal('fetch',fetcher);
    const events:AgentEvent[]=[];
    const result=await streamTurn({text:'hello',state_version:0,request_id:'same-request'},'project-one',event=>events.push(event),new AbortController().signal);
    expect(events[0].text).toBe('你好');expect(result.task.id).toBe('task-one');
    expect(fetcher.mock.calls[0][1].headers['X-Dwellwise-Project']).toBe('project-one');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it('does not automatically replay a connection that ends without a final result, in the interface language',async()=>{
    const fetcher=vi.fn().mockImplementation(async()=>new Response('data: {"type":"accepted","task_id":"one"}\n\n'));vi.stubGlobal('fetch',fetcher);
    const run=()=>streamTurn({text:'hello',state_version:0,request_id:'same-request'},'project-one',()=>{},new AbortController().signal);
    document.documentElement.lang='en';
    await expect(run()).rejects.toThrow('The connection dropped');
    document.documentElement.lang='zh-CN';
    await expect(run()).rejects.toThrow('连接中断');
    document.documentElement.lang='';
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it('reopens the saved project once when the session expired, then sends the message again',async()=>{
    const done='data: '+JSON.stringify({type:'result',view:{task:{id:'task-two',status:'completed'},session:null}})+'\n\n';
    const fetcher=vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({code:'session_expired',message:'expired'}),{status:410}))
      .mockResolvedValueOnce(new Response('{}',{status:200}))
      .mockResolvedValueOnce(new Response(done));
    vi.stubGlobal('fetch',fetcher);
    const result=await streamTurn({text:'hello',state_version:0,request_id:'r'},'project-one',()=>{},new AbortController().signal);
    expect(result.task.id).toBe('task-two');
    expect(fetcher.mock.calls[1][0]).toContain('/projects/project-one/activate');
    expect(fetcher).toHaveBeenCalledTimes(3);
  });
  it('does not retry other refusals',async()=>{
    const fetcher=vi.fn().mockResolvedValue(new Response(JSON.stringify({code:'historical_samples_retired',message:'retired'}),{status:410}));
    vi.stubGlobal('fetch',fetcher);
    await expect(streamTurn({text:'hello',state_version:0,request_id:'r'},'project-one',()=>{},new AbortController().signal)).rejects.toThrow('retired');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
