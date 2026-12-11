import {describe,it,expect} from 'vitest';
import {render,screen} from '@testing-library/react';
import {acceptsDraft,changeText,readableAnswer} from './presentation';
import EvidenceCard from './EvidenceCard';
import AnswerText from './AnswerText';

describe('readable advisor delivery',()=>{
  it('displays a model comparison as a safe table rather than raw markdown',()=>{
    render(<AnswerText text={'**合成对比**\n\n| 范围 | 数值 |\n|---|---:|\n| 样本甲 | 2 |\n\n<script>untrusted</script>'}/>);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByRole('columnheader',{name:'范围'})).toBeInTheDocument();
    expect(screen.getByRole('cell',{name:'样本甲'})).toBeInTheDocument();
    expect(document.querySelector('script')).toBeNull();
  });
  it('links a source inline only when the URL belongs to the evidence',()=>{
    render(<AnswerText text={'中位数约 $2,700（[StreetEasy, 2026-10](https://streeteasy.com/data)）。[点这里](https://phishing.example)'}
      allowedUrls={new Set(['https://streeteasy.com/data'])}/>);
    expect(screen.getByRole('link',{name:'StreetEasy, 2026-10'})).toHaveAttribute('href','https://streeteasy.com/data');
    expect(screen.queryByRole('link',{name:'点这里'})).toBeNull();
    expect(screen.getByText(/点这里/)).toBeInTheDocument();
  });
  it('renders privacy and count caps as separate natural-language conditions',()=>{
    expect(changeText('private_bathroom',true,'set',false)).toBe('需要独立使用的卫生间');
    expect(changeText('max_bedrooms',2,'set',false)).toBe('最多 2 间卧室');
    expect(changeText('max_bathrooms',2,'set',false)).toBe('最多 2 间卫生间');
    expect(changeText('shared_occupancy_limit',{max_people:3,count_basis:'total_occupants'},'set',false)).toContain('包括自己');
    expect(changeText('shared_occupancy_limit',{max_people:3,count_basis:'other_housemates'},'set',false)).toContain('不包括自己');
    expect(changeText('private_bathroom',true,'set',true)).toBe('Own bathroom needed');
    expect(changeText('shared_occupancy_limit',{max_people:3,count_basis:'total_occupants'},'set',true)).toContain('including you');
  });
  it('shows several accepted travel modes in the conversation language',()=>{
    expect(changeText('commute_mode',['transit','walk'],'set',true)).toBe('Travel mode: Transit or walk');
    expect(changeText('commute_mode',['transit','walk','bicycle'],'set',true)).toBe('Travel mode: Transit, walk or bike');
    expect(changeText('commute_mode',['transit','walk'],'set',false)).toContain('公共交通或步行');
    expect(changeText('commute_mode','compare','set',true)).toBe('Travel mode: Not decided yet');
  });
  it('keeps raw errors and legacy serialization out of prose',()=>{
    expect(readableAnswer('本轮未完成（agent_step_budget）。')).not.toContain('agent_step_budget');
    expect(readableAnswer('{"scope":{"market_ref":null}}')).not.toContain('market_ref');
  });
  it('keeps missing total costs and exclusive bathroom evidence unknown',()=>{
    const packet={tool_name:'compare_candidates',data_mode:'historical_demo',payload:{rows:[{address:'Synthetic sample',rent:2000,bedrooms:2,bathrooms:2}]}};
    const {unmount}=render(<EvidenceCard packet={packet} english={false}/>);
    expect(screen.getByText('完整月支出：未知')).toBeInTheDocument();
    expect(screen.getByText('独立卫浴：待核实')).toBeInTheDocument();
    unmount();
    render(<EvidenceCard packet={packet} english/>);
    expect(screen.getByText('Full monthly cost: Unknown')).toBeInTheDocument();
    expect(screen.getByText('Private bathroom: to be checked')).toBeInTheDocument();
  });
});

describe('typed yes to a requirements draft',()=>{
  it('accepts a plain yes, even when later sentences add details',()=>{
    for(const text of ["Yes, that sounds right. I'd ideally like to spend around $2,500 a month, but I could go up to $3,000.",'yes','对，就这样','是的。预算大概 2500','Sounds good!'])expect(acceptsDraft(text)).toBe(true);
  });
  it('does not accept a yes with a change, a no, or an unrelated message',()=>{
    for(const text of ['Yes, but make the workspace flexible.','是的，不过预算改成 3000','No, I want to share.','不对','I am not sure yet.','Yesterday I saw a place.'])expect(acceptsDraft(text)).toBe(false);
  });
});

describe('move-in in the user own words',()=>{
  it('shows the words when given, else the dates',()=>{
    expect(changeText('move_in',{text:'around March'},'set',true)).toBe('Move-in: around March');
    expect(changeText('move_in',{earliest:'2027-03-01',latest:'2027-03-31'},'set',false)).toBe('入住时间：2027-03-01 至 2027-03-31');
  });
});
