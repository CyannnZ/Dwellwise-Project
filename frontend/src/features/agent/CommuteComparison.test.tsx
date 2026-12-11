import {cleanup,render,screen,within} from '@testing-library/react';
import {afterEach,expect,it} from 'vitest';
import CommuteComparison from './CommuteComparison';

afterEach(cleanup);

function compare(parts:string[],omitted=0,transitMinutes=15){
  const packet={tool_name:'listing_commute',payload:{
    status:'ok',listing_address:'2033 1st Avenue',destination:'1468 Madison Avenue',
    journeys:[
      {mode:'transit',status:'ok',minutes:transitMinutes,parts:parts.map(mode=>({mode})),parts_omitted:omitted},
      {mode:'walk',status:'ok',minutes:15},
    ],
  }};
  render(<CommuteComparison packets={[packet]} english/>);
  const table=within(screen.getByRole('table'));
  expect(table.getAllByRole('columnheader').map(cell=>cell.textContent)).toEqual(['From','Transit','Walk']);
  return table.getAllByRole('cell').map(cell=>cell.textContent);
}

it('keeps a dash for walking-only transit even when no other home has a ride',()=>{
  expect(compare(['walk'])).toEqual(['—','15 min']);
});

it('checks the legs even when the total durations differ',()=>{
  expect(compare(['walking','walking'],0,17)).toEqual(['—','15 min']);
});

it('keeps real transit that takes as long as walking',()=>{
  expect(compare(['walk','public_transport','walk'])).toEqual(['15 min','15 min']);
});

it('does not infer walking from missing route details',()=>{
  expect(compare([])).toEqual(['15 min','15 min']);
});

it('does not infer walking from a truncated itinerary',()=>{
  expect(compare(['walk'],1)).toEqual(['15 min','15 min']);
});
