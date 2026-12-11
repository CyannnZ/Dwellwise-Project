import {describe,it,expect} from 'vitest';
import {chapterFrom,commuteText,evidenceProperties,leadFit} from './connectedPresentation';
import type {Schema} from '../../api/client';

describe('web lead fit groups',()=>{
  it('labels the group and lists what still needs checking',()=>{
    const fit=leadFit({group:'needs_check',hard_near:['budget_cap'],hard_unknown:{laundry_in_unit:'facility_unknown',risk_review:'high_risk_signal'}});
    expect(fit?.group).toBe('needs_check');
    expect(fit?.toVerify).toEqual(['Rent limit: slightly over','In-unit laundry','Risk notes need your review']);
  });
  it('asks to confirm a private landlord listing that does not say it is still for rent',()=>{
    expect(leadFit({group:'needs_check',hard_unknown:{availability:'confirm_with_landlord'}})?.toVerify).toEqual(['Ask the landlord if it is still for rent']);
  });
  it('calls only a verified match "meets your must-haves" and lists what a potential match lacks',()=>{
    expect(leadFit({group:'recommended',match_level:'verified_match',unverified_must_haves:[]})?.label).toBe('Meets your must-haves');
    const potential=leadFit({group:'recommended',match_level:'potential_match',ask_publisher:['move_in'],unverified_must_haves:['move_in','page_facts_not_host_checked']});
    expect(potential?.label).toBe('Could fit — some details to confirm');
    expect(potential?.toVerify).toEqual(['Move-in: not stated on the page','Page details not double-checked by us']);
    expect(leadFit({group:'needs_check',match_level:'missing_info',hard_unknown:{occupants:'capacity_unknown'}})?.label).toBe('Missing information');
  });
  it('ignores missing or unknown groups instead of inventing one',()=>{
    expect(leadFit(undefined)).toBeUndefined();
    expect(leadFit({group:'excluded'})).toBeUndefined();
  });
  it('carries the fit onto current-listing cards only',()=>{
    const packet={tool_name:'search_listing_pages',data_mode:'live_web_search',result_ref:'r',
      payload:{searched_at:'2026-11-25T00:00:00Z',leads:[{lead_ref:'00ab',url:'https://streeteasy.com/rental/1',title:'Studio',
        listed_rent:2400,bedrooms:0,bathrooms:1,fit:{group:'recommended',hard_unknown:{}}}]}} as unknown as Schema['AdvisorEvidence'];
    const [card]=evidenceProperties(packet);
    expect(card.fit).toEqual({group:'recommended',label:'Meets your must-haves',toVerify:[]});
    expect(card.provenance).toBe('dynamic_observation');
  });
  it('shows a net effective price as such and the current offer, never as the rent',()=>{
    const packet={tool_name:'search_listing_pages',data_mode:'live_web_search',result_ref:'r',
      payload:{searched_at:'2026-11-25T00:00:00Z',leads:[{lead_ref:'00ac',url:'https://gothampoint.com/availability',title:'Residence 2109',
        listed_rent:null,net_effective_rent:3690,offer_note:'The page currently shows an offer: "Up to 1 Month Free". This is the current offer; it is not guaranteed for your start date.',
        bedrooms:0,bathrooms:1,fit:{group:'needs_check',hard_unknown:{budget_cap:'contract_rent_not_stated_net_effective_only'}}}]}} as unknown as Schema['AdvisorEvidence'];
    const [card]=evidenceProperties(packet);
    expect(card.currentListing?.rent).toMatch(/Net effective USD 3,690\/mo/);
    expect(card.currentListing?.offer).toMatch(/not guaranteed for your start date/);
  });
});

describe('listing commute line',()=>{
  const scenario={kind:'arrival',at:'2026-12-02T09:00:00-05:00',key:'k',label:'Arriving 09:00 on the next weekday (New York time); a fixed assumption, not your schedule'};
  it('shows minutes per mode, the destination, straight-line distance and the basis',()=>{
    const result=commuteText({status:'ok',source:'TravelTime',destination:'NYU Tandon',straight_line_km:2.14,verified:true,scenario,
      modes:[{mode:'transit',status:'ok',minutes:31.6},{mode:'walk',status:'over_search_range',minutes:null},{mode:'drive',status:'no_route',minutes:null}]});
    expect(result?.line).toBe('Transit 32 min to NYU Tandon · 2.1 km straight-line');
    expect(result?.basis).toMatch(/^Arriving 09:00.*; estimated by TravelTime$/);
  });
  it('omits the entire commute line without a calculated duration',()=>{
    for(const status of ['address_not_specific','destination_not_located','no_result','no_destination','unavailable','local_limit_reached']){
      expect(commuteText({status,destination_match:'ambiguous'})).toBeNull();
    }
    for(const minutes of [null,-1,NaN,Infinity]){
      expect(commuteText({status:'ok',modes:[{mode:'walk',status:'ok',minutes},{mode:'transit',status:'over_search_range'}]})).toBeNull();
    }
    expect(commuteText(undefined)).toBeNull();
  });
  it('marks estimates whose endpoints were not exact',()=>{
    expect(commuteText({status:'ok',source:'TravelTime',verified:false,scenario,modes:[{mode:'transit',status:'ok',minutes:20}]})?.basis)
      .toMatch(/not used for your conditions/);
  });
  it('carries the commute onto the listing card',()=>{
    const packet={tool_name:'search_listing_pages',data_mode:'live_web_search',result_ref:'r',
      payload:{searched_at:'2026-11-25T00:00:00Z',leads:[{lead_ref:'00ad',url:'https://streeteasy.com/rental/2',title:'1BR',listed_rent:2900,
        commute:{status:'ok',source:'TravelTime',destination:'NYU',straight_line_km:1,verified:true,scenario,modes:[{mode:'transit',status:'ok',minutes:18}]}}]}} as unknown as Schema['AdvisorEvidence'];
    expect(evidenceProperties(packet)[0].currentListing?.commute).toBe('Transit 18 min to NYU · 1.0 km straight-line');
  });
});

it('keeps the price and timestamp observed in each turn for the same listing',()=>{
  const tasks=[3200,3100].map(price=>({id:String(price),result:{evidence:[{tool_name:'search_listing_pages',
    data_mode:'dynamic_observation',payload:{leads:[{lead_ref:'same',listed_rent:price,url:'https://example.com/unit',observed_at:'time-'+price}]}}]}}));
  const messages=[...tasks].reverse().map(task=>({role:'assistant',task_id:task.id,request_id:task.id,text:'Found a match'}));
  const chapter=chapterFrom({id:'p'} as Schema['Project'],{document:{requirements:{}}} as Schema['SessionView'],
    {tasks,messages,has_earlier:false} as unknown as Schema['AgentHistory']);
  expect(chapter.messages.map(m=>m.matches?.[0].observedAt)).toEqual(['time-3100','time-3200']);
  expect(chapter.messages[0].matches?.[0].summary).toContain('3,100');
  expect(chapter.messages[1].matches?.[0].summary).toContain('3,200');
});
