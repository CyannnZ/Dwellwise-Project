import {cleanup,render,screen} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';
import ComparisonPanel from './ComparisonPanel';
import type {Listing,Schema} from '../../api/client';

const row=(id:string,address:string):Listing=>({id,address,rent:2000,currency:'USD',bedrooms:1,bathrooms:1,layout:'one_bedroom',latitude:40.7,longitude:-74,photos:[],facilities:{},historical:true,rental_scope:null,current_available:null,total_monthly_cost:null,source_url:'https://example.org',map_url:'https://example.org/map',route_url:null,observed_at:'2016-04-01'});
afterEach(cleanup);
describe('evidence comparison rendering',()=>{
  it('does not invent default compared homes',()=>{
    render(<ComparisonPanel comparison={null} loading={false} onBack={vi.fn()}/>);
    expect(screen.getByText('Choose two to five candidates first')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
  it('preserves unknown costs and escapes source text',()=>{
    const data:Schema['ComparisonView']={state_version:0,rows:[row('a','<img src=x onerror=alert(1)>'),row('b','Example')],differences:{b:['Same price']},price_differences:{a:0,b:0},limitations:['A historical ad does not prove current availability']};
    const {container}=render(<ComparisonPanel comparison={data} loading={false} onBack={vi.fn()}/>);
    expect(screen.getAllByText('Unknown')).toHaveLength(2);
    expect(screen.getAllByText('Not decided; no even split by default')).toHaveLength(2);
    expect(container.querySelector('img[onerror]')).toBeNull();
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
  });
});
