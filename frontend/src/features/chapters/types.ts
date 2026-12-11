import type {Schema} from '../../api/client';
/** Presentation contracts. IDs and provenance survive the future API adapter. */
export type Profile = {id:string; email:string; fullName?:string; gender?:string; currentLocation?:string; avatar?:string|null; name:string};
export type Requirement = {id:string; label:string; value:string|null; kind:'hard'|'soft'|'unknown'|'exploration'; confirmed:boolean; field?:string};
export type Property = {
  id:string; title:string; address:string|null; description:string|null;
  /** commute: TravelTime estimate to the confirmed destination when minutes are available; commuteBasis: scenario and source. */
  currentListing?:{rent:string|null;offer?:string|null;moveIn?:string|null;commute?:string|null;commuteBasis?:string|null;layout:string|null;area:string|null;fees:string|null;availability:string|null;photos:string[]};
  /** Host check against confirmed conditions; absent when the lead was not grouped. */
  fit?:{group:'recommended'|'near_budget'|'needs_check';label:string;toVerify:string[]};
  photo:string|null; photoCrop?:'figma'; detailPhoto?:string; savedPhoto?:string;
  summary:string|null; rating:number|null; category:string|null; hours:string|null;
  phone:string|null; website:string|null; directions:string|null;
  sourceUrl:string|null; observedAt:string|null;
  provenance:'design_example'|'historical_listing'|'dynamic_observation';
};
export type ChatMessage = {id:string; role:'assistant'|'user'; text:string; referenceMap?:boolean; images?:Schema['ImageAttachment'][]; propertyIds?:string[]; matches?:Property[]; taskId?:string; attachments?:string[]};
export type Chapter = {id:string; ownerId:string; title:string; city:string; state:string; updatedAt:string;
  messages:ChatMessage[]; requirements:Requirement[]; properties:Property[]; wishlist:string[]; draft:string; attachments:string[];
  draftImages?:Schema['ImageAttachment'][]; mapPoint?:{x:number;y:number};
};
/** Reserved for the existing private database adapter; never inferred from likes. */
export type PrivateMemory = {id:string; ownerId:string; projectId:string|null; scope:'project'|'user';
  content:string; source:'explicit_user'; confirmed:true; revision:number; expiresAt:string|null};
export type PreviewState = {version:1; activeOwner:string|null; profiles:Profile[]; chapters:Chapter[]};
export type PreviewSeed = {profile:Profile; chapters:Chapter[]};
export type Route = {page:'home'|'signin'|'new'|'history'|'profile'}|{page:'chat';id:string};
export const basicRequirements:Requirement[] = [
  ['rental_scope','Rental type'],['budget_cap','Rent limit'],['pets','Pets'],['move_in','Move-in'],
  ['ideal_budget','Target rent'],['layout','Layout'],['commute','Commute'],['lease_months','Lease Length'],
].map(([id,label])=>({id,label,value:null,kind:'unknown',confirmed:false}));

export function requirementGroups(requirements:Requirement[],includeDefaults=true) {
  const known = new Set(requirements.map(item=>item.id));
  const rows = [...requirements,...(includeDefaults?basicRequirements.filter(item=>!known.has(item.id)):[])];
  return [
    {label:'MUST',rows:rows.filter(item=>item.kind==='hard'&&item.confirmed&&item.value)},
    {label:'PREFERENCES',rows:rows.filter(item=>item.kind==='soft'&&item.value)},
    {label:'UNDECIDED',rows:rows.filter(item=>!item.value||item.kind==='unknown'||item.kind==='exploration'||(item.kind==='hard'&&!item.confirmed))},
  ];
}
