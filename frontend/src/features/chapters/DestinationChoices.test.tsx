import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import type {Schema} from '../../api/client';
import DestinationChoices,{EarlyMap,startMap} from './DestinationChoices';

const place=(ref:string,label:string,precise:boolean,longitude:number)=>({ref,label,precise,simulated:false,confirmed:false,
  provider:'Google Maps',point:{latitude:40.72,longitude},attributions:[]}) as unknown as Schema['Place'];

afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();});

it('loads one project-bound map without exposing coordinates and keeps the external link',async()=>{
  const fetchMap=vi.fn().mockResolvedValue(new Response(new Blob(['fixture']),{headers:{'Content-Type':'image/png'}}));
  vi.stubGlobal('fetch',fetchMap);
  const revoke=vi.fn();
  vi.stubGlobal('URL',{createObjectURL:()=> 'blob:test',revokeObjectURL:revoke});
  const p=place('e'.repeat(32),'Office',true,-73.98);
  const {unmount,rerender}=render(<DestinationChoices project="project1" autoMap english disabled={false} onChoose={vi.fn()} onCorrect={vi.fn()} result={{places:[p]}}/>);
  expect((await screen.findByRole('img')).getAttribute('src')).toBe('blob:test');
  const link=screen.getByRole('link',{name:'Open Office in Google Maps'});
  expect(link.contains(screen.getByRole('img'))).toBe(true);
  expect(link.getAttribute('href')).toBe('https://www.google.com/maps/search/?api=1&query=Office');
  expect(screen.queryByText('View on map')).toBeNull();
  const props={project:'project1',english:true,disabled:false,onChoose:vi.fn(),onCorrect:vi.fn()};
  rerender(<DestinationChoices {...props} confirmedRef={p.ref} result={{places:[{...p,confirmed:true}]}}/>);
  expect(screen.getByRole('img').getAttribute('src')).toBe('blob:test');
  rerender(<DestinationChoices {...props} historical result={{places:[]}}/>);
  expect(screen.getByRole('img').getAttribute('src')).toBe('blob:test');
  expect(screen.queryByRole('button')).toBeNull();
  expect(revoke).not.toHaveBeenCalled();
  expect(fetchMap).toHaveBeenCalledOnce();
  expect(fetchMap.mock.calls[0][1].headers['X-Dwellwise-Project']).toBe('project1');
  expect(JSON.parse(fetchMap.mock.calls[0][1].body)).toEqual({ref:p.ref,compact:false,language:'en'});
  unmount();expect(revoke).toHaveBeenCalledWith('blob:test');
});

it('asks for building confirmation when the map pin only identifies the building center',()=>{
  const p={...place('a'.repeat(32),'123 Example Ave',true,-73.98),source_type:'GEOMETRIC_CENTER'};
  const choose=vi.fn();
  render(<DestinationChoices english disabled={false} onChoose={choose} onCorrect={vi.fn()} result={{places:[p],purpose:'work'}}/>);
  expect(screen.getByText(/right building/)).toBeTruthy();
  expect(choose).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Yes'}));
  expect(choose).toHaveBeenCalledOnce();
});

it('history waits for a click and a failed preview never blocks confirmation',async()=>{
  const fetchMap=vi.fn().mockRejectedValue(new Error('offline'));vi.stubGlobal('fetch',fetchMap);
  const choose=vi.fn();
  render(<DestinationChoices project="project1" english disabled={false} onChoose={choose} onCorrect={vi.fn()}
    result={{places:[place('f'.repeat(32),'Office',true,-73.98)]}}/>);
  expect(fetchMap).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Preview map here'));
  expect(await screen.findByText(/Map preview unavailable/)).toBeTruthy();
  expect(screen.getByRole('link',{name:/Open Google Maps/})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Yes'}));expect(choose).toHaveBeenCalledOnce();
});

it('lets the user pick which broad place they mean, each with a map link',()=>{
  const onReply=vi.fn();const onChoose=vi.fn();
  render(<DestinationChoices english={false} disabled={false} onChoose={onChoose} onCorrect={()=>{}} onReply={onReply}
    result={{status:'ok',areas_only:true,places:[place('a'.repeat(32),'Chinatown · Manhattan',false,-73.997),place('b'.repeat(32),'Flushing · Queens',false,-73.83)]}}/>);
  expect(screen.getByText('你说的是下面哪一处？')).toBeTruthy();
  const links=screen.getAllByRole('link',{name:'在地图上查看'});
  expect(links.map(link=>link.getAttribute('href'))).toEqual([
    'https://www.google.com/maps/search/?api=1&query=Chinatown%2C%20Manhattan','https://www.google.com/maps/search/?api=1&query=Flushing%2C%20Queens']);
  fireEvent.click(screen.getAllByRole('button',{name:'就是这一处'})[1]);
  expect(onReply).toHaveBeenCalledWith('我说的是 Flushing · Queens。');
  expect(onChoose).not.toHaveBeenCalled();
});

it('shows a map link next to each specific candidate',()=>{
  render(<DestinationChoices english disabled={false} onChoose={()=>{}} onCorrect={()=>{}}
    result={{status:'ok',places:[place('c'.repeat(32),'Example Tea · 1 Main St',true,-73.9),place('d'.repeat(32),'Example Tea · 2 Main St',true,-73.8)]}}/>);
  expect(screen.getAllByRole('link',{name:'View on map'})).toHaveLength(2);
  expect(screen.getAllByRole('button',{name:'This location'})).toHaveLength(2);
});

it('shows the ZIP disagreement before the user chooses the location',()=>{
  const onChoose=vi.fn();
  const p={...place('a'.repeat(32),'123 Example Ave, New York, NY 10001',true,-73.99),input_postcode:'10002'};
  render(<DestinationChoices english disabled={false} onChoose={onChoose} onCorrect={()=>{}}
    result={{status:'ok',places:[p]}}/>);
  expect(screen.getByText(/You entered ZIP 10002/)).toBeTruthy();
  expect(screen.getByText(/123 Example Ave, New York, NY 10001/)).toBeTruthy();
  expect(onChoose).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Yes'}));
  expect(onChoose).toHaveBeenCalledOnce();
});

it('restores a saved destination as a link without replaying a map request',()=>{
  const fetchMap=vi.fn();vi.stubGlobal('fetch',fetchMap);
  render(<DestinationChoices historical project="project1" english disabled={false} onChoose={vi.fn()} onCorrect={vi.fn()}
    result={{places:[],confirmed_query:'Office 1'}}/>);
  expect(screen.getByRole('link').getAttribute('href')).toContain('query=Office%201');
  expect(screen.queryByRole('button')).toBeNull();
  expect(fetchMap).not.toHaveBeenCalled();
});

it('shares the early map with the final choice without replaying the request',async()=>{
  const fetchMap=vi.fn().mockResolvedValue(new Response(new Blob(['map']),{headers:{'Content-Type':'image/png'}}));
  vi.stubGlobal('fetch',fetchMap);
  vi.stubGlobal('URL',{createObjectURL:()=> 'blob:shared',revokeObjectURL:vi.fn()});
  const p=place('a'.repeat(32),'Office',true,-73.9);
  const ticket=startMap(p,'one',true);
  const {rerender}=render(<EarlyMap ticket={ticket} english/>);
  expect(await screen.findByRole('img')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  rerender(<DestinationChoices project="one" ticket={ticket} autoMap result={{places:[p]}} english disabled={false} onChoose={vi.fn()} onCorrect={vi.fn()}/>);
  expect(await screen.findByRole('img')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Yes'})).toBeTruthy();
  expect(fetchMap).toHaveBeenCalledOnce();
});

it('restores an unconfirmed choice with a working map link and no second preview charge',()=>{
  const fetchMap=vi.fn();vi.stubGlobal('fetch',fetchMap);
  const p=place('c'.repeat(32),'Office',true,-73.98);
  const onChoose=vi.fn();
  render(<DestinationChoices project="one" result={{places:[p],previewed_refs:[p.ref],purpose:'work'}}
    english disabled={false} onChoose={onChoose} onCorrect={vi.fn()}/>);
  expect(screen.getByRole('link',{name:'Google Maps'}).getAttribute('href')).toContain('query=Office');
  expect(screen.queryByText('Preview map here')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Yes'}));
  expect(onChoose).toHaveBeenCalledWith(p,'work','Yes, this is my workplace.');
  expect(fetchMap).not.toHaveBeenCalled();
});

it('keeps an expired match as an exact link and only rechecks it on request',()=>{
  const fetchMap=vi.fn();vi.stubGlobal('fetch',fetchMap);
  const onReply=vi.fn(),onChoose=vi.fn();
  render(<DestinationChoices taskId="task" project="one" english disabled={false}
    result={{places:[],matched_query:'Office',match_numbers:[1],purpose:'work'}}
    onReply={onReply} onChoose={onChoose} onCorrect={vi.fn()}/>);
  expect(screen.getByRole('link').getAttribute('href')).toBe('/api/v1/agent/tasks/task/matches/1?project=one');
  expect(screen.queryByRole('button',{name:'Yes'})).toBeNull();
  expect(onReply).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Check location again'}));
  expect(onReply).toHaveBeenCalledWith('Please look up this workplace again: Office');
  expect(onChoose).not.toHaveBeenCalled();
  expect(fetchMap).not.toHaveBeenCalled();
});
