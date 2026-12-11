import {cleanup,render,screen,within} from '@testing-library/react';
import {afterEach,expect,it} from 'vitest';
import EvidenceCard from './EvidenceCard';
import ListingComparison from './ListingComparison';

afterEach(cleanup);

it('shows the host shortlist side by side and keeps unstated facts unknown',()=>{
  const leads=[{lead_ref:'a1',title:'Sunny 1BR',url:'https://streeteasy.com/rental/1'},{lead_ref:'b2',title:'Quiet 1BR',url:'https://streeteasy.com/rental/2'}];
  const rows=[
    {lead_ref:'a1',match_level:'verified_match',area:'Astoria',rent:{amount:2800,basis:'listed',vs_limit:{limit:3000,state:'within',difference:200}},
     commute:{status:'not_computed',area:'Astoria'},workspace:{stated:'Home office',seen_by:'search'},natural_light:{stated:'South-facing',seen_by:'search'},availability:{from:'now'}},
    {lead_ref:'b2',match_level:'potential_match',area:'Woodside',rent:{amount:2950,basis:'listed',vs_limit:{limit:3000,state:'within',difference:50}},
     commute:{status:'not_computed',area:'Woodside'},workspace:{stated:null},natural_light:{stated:null},availability:{basis:'listed_by_publisher'}}];
  const {container}=render(<EvidenceCard english packet={{tool_name:'search_listing_pages',data_mode:'live_web_search',payload:{leads,shortlist:{rows}}}}/>);
  const table=within(container.querySelector('table') as HTMLElement);
  expect(table.getByRole('link',{name:'Sunny 1BR'}).getAttribute('href')).toBe(leads[0].url);
  expect(table.getByText('“Home office”')).toBeTruthy();
  expect(table.getAllByText('Not stated').length).toBe(2);
  expect(table.getByText('Could fit · Woodside')).toBeTruthy();
  expect(table.getByText('Available now')).toBeTruthy();
  expect(container.querySelector('.shortlist footer')?.textContent??'').toBe('');
});

it('shows TravelTime minutes in the shortlist commute column, or why none was computed',()=>{
  const base={rent:{amount:2800,basis:'listed'},workspace:{stated:null},natural_light:{stated:null},availability:{from:'now'}};
  const rows=[{...base,lead_ref:'a1',match_level:'verified_match',commute:{status:'computed',area:'LIC',minutes:{transit:20.8,walk:55.2},straight_line_km:3.52}},
    {...base,lead_ref:'b2',match_level:'potential_match',commute:{status:'not_computed',area:'LIC',reason:'address_not_located'}}];
  const {container}=render(<EvidenceCard english packet={{tool_name:'search_listing_pages',data_mode:'live_web_search',payload:{leads:[],shortlist:{rows}}}}/>);
  const table=within(container.querySelector('table') as HTMLElement);
  expect(table.getByText('Transit 21 min · Walk 55 min · 3.5 km')).toBeTruthy();
  expect(table.getByText('Not computed (LIC)')).toBeTruthy();
  expect(screen.getByText(/TravelTime estimates assume arrival/)).toBeTruthy();
});

it('shows a listing commute with its legs, scenario and source',()=>{
  const payload={status:'ok',listing_address:'27-19 44th Drive',destination:'365 5th Avenue',direction:'to_destination',straight_line_km:3.52,
    scenario:{kind:'arrival',label:'Arriving 09:00 on the next weekday (New York time); a fixed assumption'},
    journeys:[{mode:'transit',status:'ok',minutes:20.8,parts:[{mode:'walk',minutes:4.2},{mode:'public_transport',line:'7',departure_stop:'Court Sq',arrival_stop:'5 Av',minutes:9}]},
      {mode:'walk',status:'over_search_range',minutes:null,parts:[]}]};
  render(<EvidenceCard english packet={{tool_name:'listing_commute',data_mode:'current_route_scenario',payload}}/>);
  expect(screen.getByText('Commute · 27-19 44th Drive → 365 5th Avenue',{exact:false})).toBeTruthy();
  expect(screen.getByText('Transit · 21 min')).toBeTruthy();
  expect(screen.getByText('public_transport 7 · Court Sq → 5 Av · 9 min')).toBeTruthy();
  expect(screen.getByText('Walk · over 4 h')).toBeTruthy();
  expect(screen.getByText(/fixed assumption · 3\.5 km straight-line · TravelTime/)).toBeTruthy();
});

it('shows no shortlist with fewer than two viable listings',()=>{
  const {container}=render(<EvidenceCard english packet={{tool_name:'search_listing_pages',data_mode:'live_web_search',payload:{leads:[],shortlist:null}}}/>);
  expect(container.innerHTML).toBe('');
});

it('links each market figure to its own source',()=>{
  const rows=[
    {metric:'median_asking_rent',value:1200,source_url:'https://example.org/rent'},
    {metric:'rental_inventory',value:340,source_url:'https://example.org/inventory'},
  ];
  render(<EvidenceCard english packet={{tool_name:'get_market_evidence',data_mode:'local_warehouse',payload:{market:{rows}}}}/>);
  expect(screen.getByRole('link',{name:/1,200/}).getAttribute('href')).toBe(rows[0].source_url);
  expect(screen.getByRole('link',{name:/340/}).getAttribute('href')).toBe(rows[1].source_url);
  expect(screen.getAllByRole('link')).toHaveLength(2);
});

it('shows each layout of the same area and month as its own source tag',()=>{
  const rows=[
    {area_id:'Long Island City',layout:'Studio',period:'2026-10',metric:'median_asking_rent',value:3790,source_url:'https://example.org/studio'},
    {area_id:'Long Island City',layout:'OneBd',period:'2026-10',metric:'median_asking_rent',value:4380,source_url:'https://example.org/onebd'},
  ];
  render(<EvidenceCard english packet={{tool_name:'get_market_evidence',data_mode:'local_warehouse',payload:{market:{rows}}}}/>);
  const line=screen.getByText('Long Island City').closest('.market-line')!;
  expect(line.querySelectorAll('a')).toHaveLength(2);
  expect(screen.getByText(/Median asking rent · Month: 2026-10/).tagName).toBe('SMALL');
  expect(screen.getAllByText('Long Island City')).toHaveLength(1);
  expect(screen.getByRole('link',{name:/Studio.*3,790/}).getAttribute('href')).toBe(rows[0].source_url);
  expect(screen.getByRole('link',{name:/1-bed.*4,380/}).getAttribute('href')).toBe(rows[1].source_url);
  expect(screen.queryByText(/original source|原始来源/)).toBeNull();
});

it('pools a comparison so each area appears once with one tag per layout',()=>{
  const entry=(area:string,layout:string,value:number)=>({evidence:{market:{rows:[{area_id:area,layout,period:'2026-10',metric:'median_asking_rent',value,source_url:`https://example.org/${value}`}]}}});
  const items=[entry('Greenwich Village','Studio',4195),entry('Greenwich Village','OneBd',6100),entry('Sunset Park','Studio',1950),{evidence:{market:{rows:[]}}}];
  const {container}=render(<EvidenceCard english packet={{tool_name:'query_market_comparison',data_mode:'local_warehouse',payload:{items}}}/>);
  const card=within(container);
  expect(card.getAllByText('Greenwich Village')).toHaveLength(1);
  expect(card.getAllByRole('link')).toHaveLength(3);
  expect(card.queryByText(/no comparable statistics/)).toBeNull();
});

it('leaves the card out when the query returned no statistics',()=>{
  const {container}=render(<EvidenceCard english packet={{tool_name:'get_market_evidence',data_mode:'local_warehouse',payload:{market:{rows:[]}}}}/>);
  expect(container.innerHTML).toBe('');
});

it('merges repeated comparisons by id while keeping extra units, fee totals and unknowns distinct',()=>{
  const facts={tool_name:'compare_candidates',data_mode:'current_sample',payload:{rows:[
    {id:'b',address:'Same building',bedrooms:0,facilities:{private_bathroom:false},total_monthly_cost:3510},
    {id:'c',address:'Same building',bedrooms:2,private_bathroom:true,rent:3900}]}};
  const search={tool_name:'search_listing_pages',data_mode:'live_web_search',payload:{
    leads:[{lead_ref:'a',title:'Unit A'},{lead_ref:'b',title:'Unit B'}],shortlist:{rows:[
      {lead_ref:'a',rent:{basis:'net_effective',amount:3000}},{lead_ref:'b',rent:{amount:3200}}]}}};
  const {container}=render(<ListingComparison english packets={[facts,search,facts]}/>);
  const rows=container.querySelectorAll('tbody tr');
  expect(rows).toHaveLength(3);
  expect(rows[0]).toHaveTextContent('Unit A');
  expect(rows[0]).toHaveTextContent('Net effective');
  expect(rows[0]).toHaveTextContent('Full monthly cost: Unknown');
  expect(rows[1]).toHaveTextContent('Unit B');
  expect(rows[1]).toHaveTextContent('Studio');
  expect(rows[1]).toHaveTextContent('Private bathroom: No');
  expect(rows[1]).toHaveTextContent('Full monthly cost: $3,510');
  expect(rows[2]).toHaveTextContent('Same building');
  expect(rows[2]).toHaveTextContent('Private bathroom: Yes');
  expect(rows[2]).toHaveTextContent('$3,900');
  expect(container.querySelector('details')).toBeNull();
});
