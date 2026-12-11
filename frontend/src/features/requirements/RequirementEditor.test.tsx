import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import RequirementEditor from './RequirementEditor';
import {api,type Session} from '../../api/client';
vi.mock('../../api/client',async()=>({...await vi.importActual<typeof import('../../api/client')>('../../api/client'),api:vi.fn()}));
const mocked=vi.mocked(api);
const session:Session={advisor_step:'destination',recommendation_ready:false,recommendation_approved:false,destination_needs_reconfirm:false,document:{schema_version:"dwellwise.requirements.v1",version:0,requirements:{}},pending_issues:[],summary:[],expires_in_seconds:7200,geocode_calls:0,route_calls:0,geocode_limit:3,route_limit:12};
const cards={cards:[{field:'budget_cap',label:'Rent limit',allowed_kinds:['hard'],value_schema_property:'requirements.budget_cap.value'},{field:'occupants',label:'Occupants',allowed_kinds:['soft','hard'],value_schema_property:'requirements.occupants.value'}]};

describe('explicit requirement editing',()=>{
  beforeEach(()=>{mocked.mockReset();mocked.mockImplementation(async(path)=>path==='/requirements/cards'?cards as never:{} as never);});
  afterEach(cleanup);
  it('accepts whole-number occupants without a fractional step offset',async()=>{
    render(<RequirementEditor session={session} onUpdate={vi.fn()} onError={vi.fn()}/>);
    await waitFor(()=>expect(mocked).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('What do you want to set?'),{target:{value:'occupants'}});
    const input=screen.getByLabelText('Occupants');
    fireEvent.change(input,{target:{value:'2'}});
    expect(input).toBeValid();
    expect(input).toHaveAttribute('min','1');
    expect(input).toHaveAttribute('step','1');
  });
  it('keeps budget amount, currency and price basis unknown until chosen',async()=>{
    render(<RequirementEditor session={session} onUpdate={vi.fn()} onError={vi.fn()}/>);
    await waitFor(()=>expect(mocked).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('What do you want to set?'),{target:{value:'budget_cap'}});
    expect(screen.getByLabelText('Amount')).toHaveValue(null);
    expect(screen.getByLabelText('Currency')).toHaveValue('');
    expect(screen.getByLabelText('Budget basis')).toHaveValue('');
    expect(mocked.mock.calls.filter(([,body])=>body!==undefined)).toHaveLength(0);
  });
  it('requires confirmation and sends the explicitly selected currency and basis',async()=>{
    const update=vi.fn();mocked.mockImplementation(async(path,body)=>body?{status:'applied',session:{...session,document:{version:1,requirements:{}}},issues:[]} as never:cards as never);
    render(<RequirementEditor session={session} onUpdate={update} onError={vi.fn()}/>);
    await waitFor(()=>expect(mocked).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('What do you want to set?'),{target:{value:'budget_cap'}});
    fireEvent.change(screen.getByLabelText('Amount'),{target:{value:'2400'}});
    fireEvent.change(screen.getByLabelText('Currency'),{target:{value:'CAD'}});
    fireEvent.change(screen.getByLabelText('Budget basis'),{target:{value:'monthly_total'}});
    fireEvent.click(screen.getByRole('button',{name:'Confirm this requirement'}));
    expect(mocked.mock.calls.filter(([,body])=>body!==undefined)).toHaveLength(0);
    fireEvent.click(screen.getByLabelText('I confirm submitting or explicitly changing this requirement'));
    fireEvent.click(screen.getByRole('button',{name:'Confirm this requirement'}));
    await waitFor(()=>expect(update).toHaveBeenCalled());
    const body=mocked.mock.calls.find(([,data])=>data!==undefined)?.[1];
    expect(body).toMatchObject({field:'budget_cap',kind:'hard',confirmed:true,value:{amount:2400,currency:'CAD',basis:'monthly_total'}});
  });
  it('does not clear unresolved issues without the explicit resolution option',async()=>{
    const pending={...session,pending_issues:[{code:'clarify',message:'Needs clarification'}]};
    render(<RequirementEditor session={pending} onUpdate={vi.fn()} onError={vi.fn()}/>);
    expect(screen.getByText('Change requirements with a short sentence')).toBeInTheDocument();
    expect(screen.queryByLabelText('This submission resolves the pending clarification')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('What do you want to set?'),{target:{value:'budget_cap'}});
    expect(screen.getByLabelText('This submission resolves the pending clarification')).not.toBeChecked();
  });
});
