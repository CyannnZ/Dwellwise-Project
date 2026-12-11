import {useEffect,useState} from 'react';
import type {Market,Query,Schema} from '../api/client';
import MarketPanel from '../features/market/MarketPanel';
import ListingPanel from '../features/listings/ListingPanel';
import ComparisonPanel from '../features/comparison/ComparisonPanel';
import GooglePlacesPanel from '../features/travel/GooglePlacesPanel';
import RouteExplorer from '../features/travel/RouteExplorer';
import {debugApi} from './api';

export default function Debug({onError}:{onError:(error:unknown)=>void}) {
  const [tab,setTab]=useState<'market'|'listing'|'travel'>('market');
  const [metadata,setMetadata]=useState<Schema['Metadata']|null>(null);
  const [market,setMarket]=useState<Market|null>(null);
  const [query,setQuery]=useState<Query|null>(null);
  const [selected,setSelected]=useState<string[]>([]);
  const [comparison,setComparison]=useState<Schema['ComparisonView']|null>(null);
  const [comparing,setComparing]=useState(false);
  useEffect(()=>{void debugApi<Schema['Metadata']>('/metadata').then(setMetadata).catch(onError);},[]);

  function clear(){setQuery(null);setSelected([]);setComparison(null);}
  async function compare(){
    if(!query||selected.length<2||selected.length>5)return;
    setComparing(true);
    try{setComparison(await debugApi<Schema['ComparisonView']>('/comparisons',
      {reference:query.reference,state_version:query.state_version,listing_ids:selected}));}
    catch(error){onError(error);}
    finally{setComparing(false);}
  }
  return <section aria-label="Tool debugging">
    <p className="muted">Debugging uses a separate session. The commute map uses TravelTime; place and nearby searches use the configured Google relay.</p>
    <div className="admin-actions">
      <button className="button secondary" onClick={()=>setTab('market')}>Market overview</button>
      <button className="button secondary" onClick={()=>setTab('listing')}>Listing samples</button>
      <button className="button secondary" onClick={()=>setTab('travel')}>Places and commute</button>
    </div>
    {metadata&&tab==='market'&&<MarketPanel metadata={metadata} market={market} onMarket={setMarket} onError={onError} request={debugApi}/>}
    {metadata&&tab==='listing'&&(comparison||comparing
      ? <ComparisonPanel comparison={comparison} loading={comparing} onBack={()=>setComparison(null)}/>
      : <ListingPanel version={0} query={query} selected={selected} currentAvailable={metadata.capabilities.current_snapshot_configured}
        onQuery={setQuery} onSelect={id=>setSelected(ids=>ids.includes(id)?ids.filter(item=>item!==id):[...ids,id].slice(0,10))}
        onCompare={()=>void compare()} onInvalidate={clear} onError={onError} request={debugApi}/>)}
    {metadata?.capabilities.google_places_configured&&tab==='travel'&&<GooglePlacesPanel request={debugApi}/>}
    {metadata&&tab==='travel'&&<RouteExplorer configured={metadata.capabilities.maps_configured} onError={onError} request={debugApi}/>}
  </section>;
}
