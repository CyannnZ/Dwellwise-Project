import {useEffect,useRef,useState,type CSSProperties} from 'react';
import type {Chapter} from './types';
import {citiesByState,cityEnabled} from './cities';

const starLocations=[{x:38,y:247},{x:94,y:51},{x:588,y:217},{x:429,y:460},{x:799,y:206},
  {x:834,y:162},{x:658,y:378},{x:318,y:259},{x:81,y:340}];
type Props={signedIn:boolean;chapters:Chapter[];highlight?:string;onOpen:(id:string)=>void;onCity:(state:string,city:string)=>void};
export default function UnitedStatesMap({signedIn,chapters,highlight,onOpen,onCity}:Props) {
  const wrapper=useRef<HTMLDivElement>(null);
  const object=useRef<HTMLObjectElement>(null);
  const latest=useRef({signedIn,onCity});latest.current={signedIn,onCity};
  const [scale,setScale]=useState(1);
  const [ready,setReady]=useState(0);
  const [region,setRegion]=useState<{name:string;x:number;y:number}|null>(null);
  const [point,setPoint]=useState<string|null>(null);
  const [stars]=useState(()=>[...starLocations].sort(()=>Math.random()-.5).slice(0,5).map(p=>({...p,delay:-Math.random()*7,duration:3+Math.random()*4})));
  useEffect(()=>{
    if(!wrapper.current)return;
    const observer=new ResizeObserver(([entry])=>setScale(entry.contentRect.width/900));
    observer.observe(wrapper.current);return()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    const doc=object.current?.contentDocument;if(!doc)return;
    const cleanups:(()=>void)[]=[];
    doc.getElementById('National outer boundary')?.setAttribute('pointer-events','none');
    for(const name of Object.keys(citiesByState)) {
      const node=doc.getElementById(name) as SVGGraphicsElement|null;if(!node)continue;
      node.style.cursor='pointer';node.style.pointerEvents='all';
      node.setAttribute('tabindex',signedIn?'0':'-1');node.setAttribute('role','button');node.setAttribute('aria-label',`${name} cities`);
      const show=()=>{
        if(!latest.current.signedIn)return;
        const box=node.getBBox();setPoint(null);setRegion({name,x:(box.x+box.width/2)/900*100,y:(box.y+box.height)/575*100});
      };
      const key=(event:Event)=>{const e=event as KeyboardEvent;if(e.key==='Enter'||e.key===' '){e.preventDefault();show();}if(e.key==='Escape')setRegion(null);};
      node.addEventListener('pointerenter',show);node.addEventListener('click',show);node.addEventListener('focus',show);node.addEventListener('keydown',key);
      cleanups.push(()=>{node.removeEventListener('pointerenter',show);node.removeEventListener('click',show);node.removeEventListener('focus',show);node.removeEventListener('keydown',key);});
    }
    return()=>cleanups.forEach(cleanup=>cleanup());
  },[ready,signedIn]);
  const grouped=chapters.reduce<Record<string,Chapter[]>>((groups,chapter)=>{
    if(chapter.mapPoint){const key=`${chapter.mapPoint.x},${chapter.mapPoint.y}`;(groups[key]??=[]).push(chapter);}return groups;
  },{});
  return <div className="us-map" ref={wrapper} onMouseLeave={()=>{setRegion(null);setPoint(null);}} onKeyDown={event=>{if(event.key==='Escape'){setRegion(null);setPoint(null);}}}>
    <div className="map-original" style={{transform:`scale(${scale})`}}>
      <object ref={object} data="/assets/design/us-map.svg" type="image/svg+xml" width="900" height="575" aria-label="Map of the United States. Choose cities by state." onLoad={()=>setReady(n=>n+1)}>
        <img src="/assets/design/us-map.svg" alt="Map of the United States"/>
      </object>
      {!signedIn&&stars.map((star,index)=><span key={index} className="map-star" style={{left:star.x-11.5,top:star.y-11.5,'--delay':`${star.delay}s`,'--duration':`${star.duration}s`} as CSSProperties}><img src="/assets/design/marker.svg" alt=""/></span>)}
      {signedIn&&Object.entries(grouped).map(([key,items])=>{
        const p=items[0].mapPoint!;const active=point===key||items.some(item=>item.id===highlight);
        return <button key={key} className={`map-marker ${active?'active':''}`} style={{left:p.x-11.5,top:p.y-11.5}}
          aria-label={items.map(item=>item.title).join(', ')} onMouseEnter={()=>{setRegion(null);setPoint(key);}} onFocus={()=>{setRegion(null);setPoint(key);}}
          onClick={()=>items.length===1?onOpen(items[0].id):setPoint(key)}>
          <img src={active?'/assets/design/marker-hover.svg':'/assets/design/marker.svg'} alt=""/>
        </button>;
      })}
    </div>
    {region&&signedIn&&<section className="map-popover" aria-label={`${region.name} cities`} style={{left:`${Math.min(68,Math.max(2,region.x-10))}%`,top:`${Math.min(65,region.y)}%`}}>
      <strong>{region.name}</strong>
      {citiesByState[region.name].map(city=><button key={city} disabled={!cityEnabled(region.name,city)} onClick={()=>{onCity(region.name,city);setRegion(null);}}>{city}<small>{cityEnabled(region.name,city)?'Available':'Coming soon'}</small></button>)}
    </section>}
    {point&&grouped[point]&&<section className="map-popover chapter-tooltip" aria-label="Chapters at this location" style={{left:`${Math.min(65,grouped[point][0].mapPoint!.x/9)}%`,top:`${Math.min(70,grouped[point][0].mapPoint!.y/5.75+4)}%`}}>
      {grouped[point].map(chapter=><button key={chapter.id} onClick={()=>onOpen(chapter.id)}>{chapter.title}</button>)}
    </section>}
  </div>;
}
