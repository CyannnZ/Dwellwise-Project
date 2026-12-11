import {useState} from 'react';
import {Icon} from '../../components/Icon';
import {safeUrl} from './previewStore';
import type {Property} from './types';

export function PropertyPhoto({property,variant='row'}:{property:Property;variant?:'row'|'saved'|'detail'|'attachment'}) {
  const primary=variant==='detail'?property.detailPhoto??property.photo:variant==='row'?property.photo:property.savedPhoto??property.photo;
  const [failed,setFailed]=useState<string[]>([]);
  const src=[primary,property.photo,...(property.currentListing?.photos??[])].find(url=>url&&!failed.includes(url));
  if(variant==='row'&&!src)return null;
  return <div className={`property-photo photo-${variant} ${variant==='row'&&property.photoCrop==='figma'?'figma-crop':''}`}>
    {src?<img key={src} src={src} alt={property.title} loading="lazy" referrerPolicy="no-referrer"
      onError={()=>setFailed(current=>[...current,src])}/>:<span>Photo unavailable</span>}
  </div>;
}
export function FitBadge({fit,detail=false}:{fit:NonNullable<Property['fit']>;detail?:boolean}) {
  return <div className={`fit-badge fit-${fit.group}`}><strong>{fit.label}</strong>
    {fit.toVerify.length>0&&(detail
      ?<ul>{fit.toVerify.map(item=><li key={item}>{item}</li>)}</ul>
      :<span> · {fit.toVerify.join(' · ')}</span>)}</div>;
}
export function PropertyRow({property,liked,onLike,onOpen}:{property:Property;liked:boolean;onLike:()=>void;onOpen:()=>void}) {
  const source = property.provenance === 'dynamic_observation' && safeUrl(property.sourceUrl);
  const listing=property.currentListing;
  const base=listing?.rent?.match(/^USD ([\d,]+)\/mo$/);
  return <article className="property-row">
    <div className="property-copy">
      {(listing||property.fit)&&<div className="property-top">
        {listing&&<p className={base?'property-rent':'property-rent rent-note'}>
          {base?<>${base[1]}<small> / mo</small></>:listing.rent??'Rent not listed'}
        </p>}
        {property.fit&&<div className={`fit-badge fit-${property.fit.group}`}>{property.fit.label}</div>}
      </div>}
      {source
        ? <a className="property-title" href={source} target="_blank" rel="noopener noreferrer">{property.title}</a>
        : <button className="property-title" onClick={onOpen} aria-label={`View ${property.title}`}>{property.title}</button>}
      {property.address&&property.address!==property.title&&<p className="property-address">{property.address}</p>}
      {property.description&&<p className="property-description">{property.description}</p>}
      {(property.currentListing?.moveIn||property.currentListing?.offer||property.currentListing?.commute)&&<dl className="row-notes">
        {property.currentListing.commute&&<div><dt>Commute</dt><dd title={property.currentListing.commuteBasis??undefined}>{property.currentListing.commute}</dd></div>}
        {property.currentListing.moveIn&&<div><dt>Move-in</dt><dd>{property.currentListing.moveIn}</dd></div>}
        {property.currentListing.offer&&<div><dt>Offer</dt><dd>{property.currentListing.offer}</dd></div>}
      </dl>}
      {!!property.fit?.toVerify.length&&<p className="property-checks">{property.fit.toVerify.join(' · ')}</p>}
    </div>
    <div className="property-media">
      <PropertyPhoto property={property}/>
      <button type="button" className="like-property" aria-label={`${liked?'Remove from':'Add to'} wishlist: ${property.title}`} aria-pressed={liked} onClick={onLike}><Icon name="heart" size={21}/></button>
    </div>
  </article>;
}
export function Wishlist({properties,attachments,onAttach,onOpen}:{properties:Property[];attachments:string[];onAttach:(id:string)=>void;onOpen:(id:string)=>void;onClose?:()=>void}) {
  return <section className="wishlist-panel" aria-label="Wishlist">
    <div className="wishlist-scroll">{properties.length?<div className="wishlist-grid">{properties.map(property=><article className="saved-property" key={property.id}>
      <div className="saved-photo-wrap"><button className="photo-open" onClick={()=>onOpen(property.id)} aria-label={`View ${property.title}`}><PropertyPhoto property={property} variant="saved"/></button>
        <button className="icon-button attach-property" aria-label={`Add ${property.title} to chat`} disabled={attachments.includes(property.id)} onClick={()=>onAttach(property.id)}><Icon name={attachments.includes(property.id)?'check':'plus'} size={20}/></button></div>
      <button className="saved-title" onClick={()=>onOpen(property.id)}>{property.title}</button>
      <p className="saved-summary">{property.summary??'Details unknown'}</p>
      {safeUrl(property.sourceUrl)?<a className="property-link" href={safeUrl(property.sourceUrl)} target="_blank" rel="noreferrer">Link <Icon name="link" size={12}/></a>:<span className="property-link link-unavailable" title="No verified source link is available">Link unavailable</span>}
    </article>)}</div>:<div className="empty-wishlist"><Icon name="heart" size={32}/><h2>Your wishlist starts here</h2><p>Tap a heart on any recommendation to save it to this chapter.</p></div>}</div>
  </section>;
}
export function PropertyDetail({property,onClose,onAttach,attached}:{property:Property;onClose:()=>void;onAttach:()=>void;attached:boolean}) {
  const street=property.address?.split(',')[0];
  return <section className="property-detail" aria-label={`Property details: ${property.title}`}>
    <div className="detail-close-anchor">
      <button type="button" className="icon-button glass-close" onClick={onClose} aria-label="Close property details"><Icon name="close" size={22}/></button>
    </div>
    <div className="detail-hero"><PropertyPhoto property={property} variant="detail"/></div>
    <div className="detail-content">
      <h2>{property.title}{street&&!property.currentListing&&` @ ${street}`}</h2>
      {property.currentListing?<><p>{property.address}</p>{property.fit&&<FitBadge fit={property.fit} detail/>}<dl className="listing-facts">{Object.entries({Rent:property.currentListing.rent,Layout:property.currentListing.layout,Area:property.currentListing.area,Fees:property.currentListing.fees,Availability:property.currentListing.availability,...(property.currentListing.commute?{Commute:property.currentListing.commuteBasis?`${property.currentListing.commute} (${property.currentListing.commuteBasis})`:property.currentListing.commute}:{}),...(property.currentListing.moveIn?{'Move-in':property.currentListing.moveIn}:{}),...(property.currentListing.offer?{Offer:property.currentListing.offer}:{})}).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value??'Not listed'}</dd></div>)}</dl>
        {property.currentListing.photos.length>0&&<div className="listing-gallery">{property.currentListing.photos.map((url,i)=><a key={url} href={url} target="_blank" rel="noreferrer"><img src={url} alt={`${property.title}, photo ${i+1}`} loading="lazy"/></a>)}</div>}
        {safeUrl(property.sourceUrl)&&<a href={safeUrl(property.sourceUrl)} target="_blank" rel="noreferrer">Original listing</a>}</>:<><div className="property-rating"><img src="/assets/design/star.svg" alt=""/><span>{property.rating?.toFixed(1)??'Rating unknown'}{property.category&&` · ${property.category}`}</span></div>
      <div className="detail-actions">{safeUrl(property.directions)?<a className="dw-button primary" href={safeUrl(property.directions)} target="_blank" rel="noreferrer">Directions</a>:<button className="dw-button primary" disabled title="Verified directions are not available">Directions</button>}
        {safeUrl(property.website)?<a className="dw-button secondary" href={safeUrl(property.website)} target="_blank" rel="noreferrer">Website</a>:<button className="dw-button secondary" disabled title="Verified website is not available">Website</button>}</div>
      <dl className="property-contact">
        <div><dt><img src="/assets/design/clock.svg" alt="Hours"/></dt><dd>{property.hours??'Opening hours unknown'}</dd></div>
        <div><dt><img src="/assets/design/pin.svg" alt="Address"/></dt><dd>{property.address??'Address unknown'}</dd></div>
        <div><dt><img src="/assets/design/phone.svg" alt="Phone"/></dt><dd>{property.phone??'Phone unknown'}</dd></div>
      </dl></>}
      <p className="detail-description">{property.description??'Description unavailable.'}</p>
      <p className="property-provenance">{property.provenance==='design_example'?'Design example · availability not verified':property.provenance==='historical_listing'?'Historical listing · recheck availability':'Page observation · recheck availability'}<br/>{property.observedAt?`Observed ${property.observedAt}`:'Observation time unknown'}</p>
    </div>
    <footer><button className="dw-button primary glass" onClick={onAttach} disabled={attached}><Icon name="corner-right" size={24}/>{attached?'Added to chat':'Add to chat'}</button></footer>
  </section>;
}
