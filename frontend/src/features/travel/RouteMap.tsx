import {useEffect} from 'react';
import {MapContainer,TileLayer,CircleMarker,Popup,Polyline,Polygon,useMap} from 'react-leaflet';
import {latLngBounds,type LatLngTuple} from 'leaflet';
import type {Schema} from '../../api/client';
import 'leaflet/dist/leaflet.css';
type Place=Schema['Place'];type Result=Schema['TravelView'];
const point=(p:Schema['Point']):LatLngTuple=>[p.latitude,p.longitude];
const colors:Record<string,string>={walk:'#247d58',drive:'#365fbe',transit:'#9656a1'};
function Fit({points}:{points:LatLngTuple[]}){const map=useMap();useEffect(()=>{if(points.length)map.fitBounds(latLngBounds(points),{padding:[24,24],maxZoom:16});},[map,points]);return null;}
export default function RouteMap({places,result}:{places:Place[];result:Result|null}){
 if(places.some(p=>p.provider==='Google Maps')||result?.provider==='Google Maps')return null;
 const points=[...places.map(p=>point(p.point)),...(result?.shapes??[]).flatMap(s=>s.shell.map(point)),...(result?.journeys??[]).flatMap(j=>(j.parts??[]).flatMap(p=>(p.points??[]).map(point)))];
 return <div className="listing-map" aria-label="Places and commute map"><MapContainer center={places.length?point(places[0].point):[40.748,-73.978]} zoom={11} scrollWheelZoom={false}>
  <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · <a href="https://docs.traveltime.com/api/overview/introduction">TravelTime</a>'/><Fit points={points}/>
  {places.map(p=><CircleMarker key={p.ref} center={point(p.point)} radius={7}><Popup>{p.label} · {p.precise?'Address point':'Approximate location'}{p.confirmed?' · checked':''}</Popup></CircleMarker>)}
  {(result?.shapes??[]).map((s,i)=><Polygon key={i} positions={[s.shell.map(point),...(s.holes??[]).map(h=>h.map(point))]} pathOptions={{color:colors[s.mode],fillOpacity:.12}}/>)}
  {(result?.journeys??[]).flatMap((j,i)=>(j.parts??[]).map((p,k)=><Polyline key={`${i}-${k}`} positions={(p.points??[]).map(point)} pathOptions={{color:colors[j.mode],weight:4}}/>))}
 </MapContainer></div>;
}
