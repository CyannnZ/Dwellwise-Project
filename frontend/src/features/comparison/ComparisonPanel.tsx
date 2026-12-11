import {money,layoutLabel,type Schema} from '../../api/client';
import {Icon} from '../../components/Icon';

export default function ComparisonPanel({comparison,loading,onBack}: {comparison:Schema['ComparisonView']|null;loading:boolean;onBack:()=>void}) {
  return <>
    <div className="page-intro"><div><h1>Candidate comparison</h1></div><button className="button secondary" onClick={onBack}>Back to listing samples</button></div>
    {!comparison?<section className="empty-state panel"><Icon name="layers" size={38}/><h2>{loading?'Checking candidates…':'Choose two to five candidates first'}</h2><button className="button primary" onClick={onBack}>View listing samples</button></section>:<>
      <section className="panel comparison-scroll"><table className="comparison-table"><caption>How do the candidates you chose differ?</caption><thead><tr><th>Item</th>{comparison.rows.map(r=><th key={r.id}>{r.photos[0]&&<img src={r.photos[0]} alt={`Original listing photo of ${r.address}`}/>}<h3>{r.address}</h3><span className="pill amber">Historical listing</span></th>)}</tr></thead><tbody>
        <tr><th>Advertised base rent</th>{comparison.rows.map(r=><td key={r.id} className="table-rent">{money(r.rent,r.currency)}</td>)}</tr>
        <tr><th>Rent difference from the first</th>{comparison.rows.map(r=>{const diff=comparison.price_differences[r.id];return <td key={r.id}>{diff==null?'Unknown':diff===0?'Reference / same':`${diff>0?'+':'−'}${money(Math.abs(diff))}`}</td>;})}</tr>
        <tr><th>Layout / bathrooms</th>{comparison.rows.map(r=><td key={r.id}>{layoutLabel(r.layout)} / {r.bathrooms??'unknown'} bath</td>)}</tr>
        <tr><th>Full monthly cost</th>{comparison.rows.map(r=><td key={r.id}>{money(r.total_monthly_cost)}</td>)}</tr>
        <tr><th>Whole place or room</th>{comparison.rows.map(r=><td key={r.id}>{r.rental_scope==='whole_unit'?'Whole place':r.rental_scope==='shared'?'Shared / room':'Not stated in the listing'}</td>)}</tr>
        {(['laundry_in_unit','elevator','cats_allowed','parking'] as const).map((field,i)=><tr key={field}><th>{['In-unit laundry','Elevator','Cats allowed','Parking'][i]}</th>{comparison.rows.map(r=><td key={r.id}>{r.facilities[field]===true?'Mentioned in the listing':r.facilities[field]===false?'Listing says no':'Not stated in the listing'}</td>)}</tr>)}
        <tr><th>Available now / move-in date</th>{comparison.rows.map(r=><td key={r.id}>To be checked</td>)}</tr>
        <tr><th>Your share</th>{comparison.rows.map(r=><td key={r.id}>Not decided; no even split by default</td>)}</tr>
        <tr><th>Look further</th>{comparison.rows.map(r=><td key={r.id}><a href={r.map_url} target="_blank" rel="noreferrer">Location <Icon name="link" size={14}/></a>{r.route_url&&<a href={r.route_url} target="_blank" rel="noreferrer">Route to the destination</a>}</td>)}</tr>
      </tbody></table></section>
      <section className="panel differences"><h2>Specific differences from the first candidate</h2>{comparison.rows.slice(1).map(r=><article key={r.id}><h3>{r.address}</h3>{comparison.differences[r.id]?.map((text,i)=><p key={i}>{text}</p>)}</article>)}</section>
    </>}
  </>;
}
