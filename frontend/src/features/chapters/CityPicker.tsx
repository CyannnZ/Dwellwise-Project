import {useEffect,useRef,useState} from 'react';
import {Icon} from '../../components/Icon';

export default function CityPicker({value,onChange}:{value:string;onChange:(city:string)=>void}) {
  const [open,setOpen]=useState(false);
  const root=useRef<HTMLDivElement>(null);const option=useRef<HTMLButtonElement>(null);
  useEffect(()=>{if(open)option.current?.focus();},[open]);
  useEffect(()=>{const close=(event:PointerEvent)=>{if(!root.current?.contains(event.target as Node))setOpen(false);};document.addEventListener('pointerdown',close);return()=>document.removeEventListener('pointerdown',close);},[]);
  return <div className="city-picker" ref={root} onKeyDown={event=>{if(event.key==='Escape'){setOpen(false);root.current?.querySelector('button')?.focus();}}}>
    <button type="button" className="field city-trigger" aria-expanded={open} aria-controls="city-options" onClick={()=>setOpen(!open)}><span className={value?'':'placeholder'}>{value||'Select a city'}</span><Icon name="chevron-down" size={24}/></button>
    {open&&<section className="city-options" id="city-options" aria-label="Cities">
      <button ref={option} type="button" onClick={()=>{
        onChange('New York');
        setOpen(false);
        root.current?.querySelector('button')?.focus();
      }}>New York</button>
    </section>}
  </div>;
}
