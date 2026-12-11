import {useEffect} from 'react';
import {MapContainer, TileLayer, CircleMarker, Popup, useMap} from 'react-leaflet';
import {latLngBounds} from 'leaflet';
import type {Listing} from '../../api/client';
import {money,layoutLabel} from '../../api/client';
import 'leaflet/dist/leaflet.css';

function Bounds({rows}:{rows:Listing[]}) {
  const map=useMap();
  useEffect(()=>{if(rows.length)map.fitBounds(latLngBounds(rows.map(r=>[r.latitude!,r.longitude!])),{padding:[32,32],maxZoom:13});},[rows,map]);
  return null;
}

export default function ListingMap({rows}:{rows:Listing[]}) {
  const located=rows.filter(r=>r.latitude!=null&&r.longitude!=null&&Number.isFinite(r.latitude)&&Number.isFinite(r.longitude));
  return <div className="listing-map" aria-label="Candidate location map"><MapContainer center={[40.748,-73.978]} zoom={11} scrollWheelZoom={false}>
    <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"/>
    <Bounds rows={located}/>{located.map((r,i)=><CircleMarker key={r.id} center={[r.latitude!,r.longitude!]} radius={9} pathOptions={{color:'#fff',weight:2,fillColor:'#28634f',fillOpacity:1}}><Popup><strong>{i+1}. {r.address??'Address not stated'}</strong><p>{money(r.rent)} / month · {layoutLabel(r.layout)}</p><p>Original listing coordinates not verified one by one</p></Popup></CircleMarker>)}
  </MapContainer><span className="map-label">{rows.every(r=>r.historical)?'Historical listing points':'Source coordinates'} · not a commute zone</span></div>;
}
