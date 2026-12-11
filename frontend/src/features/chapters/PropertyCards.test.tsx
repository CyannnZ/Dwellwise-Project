import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';
import {PropertyDetail,PropertyRow} from './PropertyCards';
import type {Property} from './types';
import {evidenceProperties} from './connectedPresentation';

const lead:Property={id:'00ab',title:'Studio on 31st St',address:'12-34 31st St',description:'Studio.',summary:null,
  currentListing:{rent:'USD 2,650/mo',layout:'Studio · 1 bath',area:null,fees:null,availability:'Available Jan 1',photos:[]},
  fit:{group:'needs_check',label:'Needs checking',toVerify:['Rent limit: slightly over','In-unit laundry']},
  photo:null,rating:null,category:null,hours:null,phone:null,website:null,directions:null,
  sourceUrl:'https://streeteasy.com/rental/1',observedAt:'2026-11-25T00:00:00Z',provenance:'dynamic_observation'};
afterEach(cleanup);
describe('web lead cards',()=>{
  it('links the recommendation to the source and keeps the wishlist button independent',()=>{
    const like=vi.fn(), open=vi.fn();
    render(<PropertyRow property={lead} liked={false} onLike={like} onOpen={open}/>);
    const link=screen.getByRole('link',{name:lead.title});
    expect(link.getAttribute('href')).toBe(lead.sourceUrl);
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.queryByText(/Photo unavailable|View photos on/i)).toBeNull();
    expect(document.querySelector('.photo-row')).toBeNull();
    const heart=screen.getByRole('button',{name:/Add to wishlist/});
    expect(link.contains(heart)).toBe(false);
    fireEvent.click(heart);
    expect(like).toHaveBeenCalledOnce();
    expect(open).not.toHaveBeenCalled();
  });
  it('tries the next unit photo then collapses the photo area on failure',()=>{
    const photos=['https://cdn.example.org/a.jpg','https://cdn.example.org/b.jpg'];
    render(<PropertyRow property={{...lead,photo:photos[0],currentListing:{...lead.currentListing!,photos}}}
      liked={false} onLike={vi.fn()} onOpen={vi.fn()}/>);
    const first=screen.getByRole('img',{name:lead.title});
    expect(first.getAttribute('src')).toBe(photos[0]);
    fireEvent.error(first);
    const second=screen.getByRole('img',{name:lead.title});
    expect(second.getAttribute('src')).toBe(photos[1]);
    fireEvent.error(second);
    expect(document.querySelector('.photo-row')).toBeNull();
    expect(screen.getByRole('link').getAttribute('href')).toBe(lead.sourceUrl);
    expect(screen.getByRole('button',{name:/Add to wishlist/})).toBeTruthy();
  });
  it('keeps the net effective label when the contract rent is unknown',()=>{
    const rent='Net effective USD 2,650/mo (lease rent not stated)';
    render(<PropertyRow property={{...lead,currentListing:{...lead.currentListing!,rent}}} liked={false} onLike={vi.fn()} onOpen={vi.fn()}/>);
    expect(screen.getByText(rent)).toBeTruthy();
  });
  it('shows the group, what to check, the price and the move-in and offer notes in the chat row',()=>{
    const listing={...lead.currentListing!,moveIn:'The page says it is available now.',offer:'Up to 1 month free, seen today.'};
    render(<PropertyRow property={{...lead,currentListing:listing}} liked={false} onLike={vi.fn()} onOpen={vi.fn()}/>);
    expect(screen.getByText('Needs checking')).toBeTruthy();
    expect(screen.getByText(/Rent limit: slightly over · In-unit laundry/)).toBeTruthy();
    expect(screen.getByText('$2,650').textContent).toBe('$2,650 / mo');
    expect(screen.getByText('The page says it is available now.')).toBeTruthy();
    expect(screen.getByText('Up to 1 month free, seen today.')).toBeTruthy();
  });
  it('hides a missing commute in both views without hiding move-in information',()=>{
    const [property]=evidenceProperties({tool_name:'search_listing_pages',data_mode:'live_web_search',result_ref:'r',
      payload:{leads:[{lead_ref:'a',title:'Test apartment',move_in_note:'Available now',
        commute:{status:'destination_not_located',destination_match:'ambiguous'}}]}});
    render(<><PropertyRow property={property} liked={false} onLike={vi.fn()} onOpen={vi.fn()}/>
      <PropertyDetail property={property} onClose={vi.fn()} onAttach={vi.fn()} attached={false}/></>);
    expect(screen.queryByText('Commute')).toBeNull();
    expect(screen.getAllByText('Available now')).toHaveLength(2);
  });
  it('shows the commute in the chat row and with its basis in the detail view',()=>{
    const listing={...lead.currentListing!,commute:'Transit 32 min to NYU · 2.1 km straight-line',commuteBasis:'Arriving 09:00 on the next weekday; estimated by TravelTime'};
    render(<PropertyRow property={{...lead,currentListing:listing}} liked={false} onLike={vi.fn()} onOpen={vi.fn()}/>);
    expect(screen.getByText('Commute')).toBeTruthy();
    expect(screen.getByText(listing.commute).getAttribute('title')).toBe(listing.commuteBasis);
    cleanup();
    render(<PropertyDetail property={{...lead,currentListing:listing}} onClose={vi.fn()} onAttach={vi.fn()} attached={false}/>);
    expect(screen.getByText(/Transit 32 min to NYU · 2\.1 km straight-line \(Arriving 09:00/)).toBeTruthy();
  });
  it('list each item to verify in the detail view, with unknown fees left unknown',()=>{
    render(<PropertyDetail property={lead} onClose={vi.fn()} onAttach={vi.fn()} attached={false}/>);
    expect(screen.getAllByRole('listitem').map(item=>item.textContent)).toEqual(['Rent limit: slightly over','In-unit laundry']);
    expect(screen.getAllByText('Not listed').length).toBeGreaterThan(0);
  });
  it('opens saved details when there is no usable listing link',()=>{
    const open=vi.fn();
    render(<PropertyRow property={{...lead,sourceUrl:'javascript:void(0)'}} liked onLike={vi.fn()} onOpen={open}/>);
    expect(screen.queryByRole('link')).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:`View ${lead.title}`}));
    expect(open).toHaveBeenCalledOnce();
  });
});
