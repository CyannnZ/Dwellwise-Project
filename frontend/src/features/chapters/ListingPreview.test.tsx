import {render,screen} from '@testing-library/react';
import {it,expect} from 'vitest';
import {ListingPreview} from './ListingPreview';

const studio={url:'https://example.org/1',domain:'example.org',title:'Sunny studio',bedrooms:0,
  listed_rent:2400,observed_at:'2026-12-07T16:00:00Z'};

it('replaces preliminary listings with the latest batch, with no premature save controls',()=>{
  const {rerender}=render(<ListingPreview rows={[studio]} english/>);
  expect(screen.getByRole('link')).toHaveAttribute('href',studio.url);
  expect(screen.getByText('Studio · $2,400/mo base')).toBeInTheDocument();
  expect(screen.getByText(/final list may change/)).toBeInTheDocument();
  expect(screen.queryByRole('button')).toBeNull();
  rerender(<ListingPreview rows={[studio,{...studio,url:'https://example.org/2',title:'Second',listed_rent:null}]} english={false}/>);
  expect(screen.getAllByRole('link')).toHaveLength(2);
  expect(screen.getByText(/基础月租未知/)).toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent('已找到 2 套房源');
  rerender(<ListingPreview rows={[]} english/>);
  expect(screen.queryByRole('link')).toBeNull();
});

it('does not render mismatched domains or unsafe URLs',()=>{
  render(<ListingPreview english rows={['javascript:alert(1)','https://elsewhere.org','https://fake@example.org'].map(url=>({...studio,url}))}/>);
  expect(screen.queryByRole('link')).toBeNull();
});
