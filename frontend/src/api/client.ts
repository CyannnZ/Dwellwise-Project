import type { components } from './generated';
export type Schema = components['schemas'];
export type Session = Schema['SessionView'];
export type Listing = Schema['ListingView'];
export type Query = Schema['QueryView'];
export type Market = Schema['MarketView'];

/** Text in the interface language (the page's lang, else the browser), for messages with no conversation context. */
export function uiText(english: string, chinese: string) {
  const lang = (typeof document !== 'undefined' && document.documentElement.lang) || (typeof navigator !== 'undefined' ? navigator.language : 'en');
  return lang.toLowerCase().startsWith('zh') ? chinese : english;
}

export class ApiError extends Error {
  constructor(public status: number, public payload: Record<string, unknown>) {
    super(String(payload.message ?? uiText('That did not go through. Please try again.', '操作暂未完成，请稍后重试。')));
  }
}

const base = import.meta.env.VITE_API_BASE_URL || '/api/v1';
export function savedMapUrl(project:string,task:string,number:number){
  return base+'/agent/tasks/'+encodeURIComponent(task)+'/matches/'+number+'?project='+encodeURIComponent(project);
}
export async function staticMap(project:string, body:Schema['StaticMapRequest']){
  const response=await fetch(base+'/travel/static-map',{
    method:'POST',credentials:'include',signal:AbortSignal.timeout(22000),
    headers:{'Content-Type':'application/json','X-Dwellwise-Project':project},
    body:JSON.stringify(body),
  });
  if(!response.ok||response.headers.get('Content-Type')!=='image/png')throw new Error('Map unavailable');
  return response.blob();
}
let activeProject: string | null = null;
export function setActiveProject(project: string | null) {activeProject=project;}
/** The server keeps sessions in memory: a restart or a long idle period drops them, while the project
    itself is saved. Reopen the saved project (a new session for the same project, no external calls). */
export async function reopenProject(project: string) {
  const response = await fetch(`${base}/projects/${encodeURIComponent(project)}/activate`, {
    method: 'POST', credentials: 'include', headers: {'Content-Type':'application/json'}, body: '{}', signal: AbortSignal.timeout(30000)});
  return response.ok;
}

// A page reload must not discard the live choices waiting for the user's confirmation.
// Only an absent/expired session or a deliberate switch requires a new project session.
export async function openWorkspace(project:string):Promise<Schema['Workspace']>{
  const path='/projects/'+encodeURIComponent(project);
  try{
    const current=await request<Schema['Workspace']>(path+'/workspace',undefined,'GET',project);
    if(!(current instanceof Response))return current;
    // request() returns an unparsed response only for session_expired.
  }catch(error){
    if(!(error instanceof ApiError && (
      (error.status===401 && error.payload.code==='session_required') ||
      (error.status===409 && error.payload.code==='project_changed')
    )))throw error;
  }
  return api<Schema['Workspace']>(path+'/activate',{});
}

/** True when the request was refused only because the session expired. Nothing ran, so one retry
    after reopening the project is not a replay. */
export async function sessionExpired(response: Response) {
  if (response.status !== 410) return false;
  try { return (await response.clone().json())?.code === 'session_expired'; } catch { return false; }
}

export async function api<T>(path: string, body?: unknown, method?: string, project?:string): Promise<T> {
  const target = project || activeProject;
  const first = await request<T>(path, body, method, project);
  if (!(first instanceof Response)) return first;
  if (!target || /\/activate$/.test(path) || !(await reopenProject(target))) return read<T>(first);
  const second = await request<T>(path, body, method, project);
  return second instanceof Response ? read<T>(second) : second;
}

async function read<T>(response: Response): Promise<T> {
  let data;
  try { data = await response.json(); }
  catch { throw new ApiError(502, {code:'invalid_response',message:uiText('The server sent an unexpected response. Please try again.','服务响应格式不正确，请稍后重试。')}); }
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}

/** One request; an expired-session refusal comes back as the raw response so the caller can reopen and retry. */
async function request<T>(path: string, body?: unknown, method?: string, project?:string): Promise<T | Response> {
  const scoped=/^\/(requirements|listings|comparisons|recommendations|destinations|commutes|market|agent|travel)(\/|$)/.test(path)||/\/selection$|\/workspace$|^\/tasks\/.*\/(run|resume|context)$/.test(path);
  const response = await fetch(base + path, {
    method: method ?? (body === undefined ? 'GET' : 'POST'), credentials: 'include',
    signal: AbortSignal.timeout(path==='/agent/turn'?240000:30000),
    headers: {...(body===undefined?{}:{'Content-Type':'application/json'}),...((project||(activeProject&&scoped))?{'X-Dwellwise-Project':project||activeProject!}:{})},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (await sessionExpired(response)) return response;
  return read<T>(response);
}

export const requestId = () => crypto.randomUUID();
export function money(value: number | null | undefined, currency = 'USD', english?: boolean) {
  const en = english ?? uiText('en', 'zh') === 'en';
  return value == null ? (en ? 'Unknown' : '未知') : new Intl.NumberFormat(en ? 'en-US' : 'zh-CN', {style:'currency', currency, maximumFractionDigits:0}).format(value);
}
export function layoutLabel(value: number | string | null | undefined) {
  const names: Record<string, string> = {All:'All layouts', Studio:'Studio', studio:'Studio',
    OneBd:'1 bedroom', one_bedroom:'1 bedroom', TwoBd:'2 bedrooms', two_bedroom:'2 bedrooms', ThreePlusBd:'3+ bedrooms', three_plus:'3+ bedrooms'};
  return typeof value === 'number' ? value === 0 ? names.studio : `${value} bedroom${value === 1 ? '' : 's'}` : names[value ?? ''] ?? 'Layout not stated';
}
