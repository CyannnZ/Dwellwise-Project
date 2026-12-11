import type {Chapter,PreviewSeed,PreviewState,Route} from './types';
import {basicRequirements} from './types';

// A tab-scoped UI preview, NOT authentication or a replacement for private SQLite.
// No API, database, model, travel provider or long-term memory is called here.
const key='dwellwise.frontend-preview.v1';
export function readPreview(seed?:PreviewSeed):PreviewState {
  if(seed)return {version:1,activeOwner:seed.profile.id,profiles:[seed.profile],chapters:seed.chapters};
  try {
    const value=JSON.parse(sessionStorage.getItem(key)??'null') as PreviewState|null;
    if(value?.version===1&&Array.isArray(value.profiles)&&Array.isArray(value.chapters)&&
      value.profiles.every(p=>typeof p.id==='string'&&typeof p.email==='string'&&typeof p.name==='string')&&
      value.chapters.every(p=>typeof p.id==='string'&&typeof p.ownerId==='string'&&Array.isArray(p.messages)&&Array.isArray(p.properties)&&Array.isArray(p.requirements)&&Array.isArray(p.wishlist)&&Array.isArray(p.attachments)))return value;
  }catch {/* Blocked or corrupt storage starts a clean preview. */}
  return {version:1,activeOwner:null,profiles:[],chapters:[]};
}
export function savePreview(state:PreviewState):boolean {
  try{sessionStorage.setItem(key,JSON.stringify(state));return true;}catch{return false;}
}
export function newChapter(ownerId:string):Chapter {
  return {id:crypto.randomUUID(),ownerId,title:'New York · New chapter',city:'New York',state:'New York',updatedAt:new Date().toISOString(),
    messages:[{id:crypto.randomUUID(),role:'assistant',text:'Hi, welcome to New York! Where will you be heading most days — school, work, or somewhere else?'}],
    requirements:basicRequirements.map(item=>({...item})),properties:[],wishlist:[],draft:'',attachments:[],mapPoint:{x:799.43,y:205.64}};
}
export function readRoute():Route {
  const hash=location.hash.slice(1);
  if(hash.startsWith('chapter/'))return {page:'chat',id:hash.slice(8)};
  return {page:['signin','new','history','profile'].includes(hash)?hash as 'signin'|'new'|'history'|'profile':'home'};
}
export function routeHash(route:Route) {return route.page==='chat'?`chapter/${route.id}`:route.page;}
export function safeUrl(value:string|null):string|undefined {
  if(!value)return undefined;
  try{const url=new URL(value);return ['https:','http:'].includes(url.protocol)?url.href:undefined;}catch{return undefined;}
}
