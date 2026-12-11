"""Render the public synthetic local-routing run without querying a map API."""
import argparse
import html
import json
from pathlib import Path
import shutil
from .acquire import ROOT


def render(output):
    result = json.loads((output/'result.json').read_text(encoding='utf-8'))
    assets = output/'assets'
    assets.mkdir(exist_ok=True)
    for name in ('leaflet.js','leaflet.css'):
        shutil.copy2(ROOT/'frontend/node_modules/leaflet/dist'/name,assets/name)
    fixture = json.loads((ROOT/'evals/local_routing/nyc.json').read_text())
    rows = []
    names = {'nearby_demo':'Sample near the school','midtown_demo':'Midtown sample','brooklyn_demo':'Brooklyn sample',
             'queens_demo':'Queens sample','uptown_demo':'Uptown sample','outside_extract_demo':'Control point outside coverage'}
    for i, origin in enumerate(fixture['origins']):
        values = [result['matrices'][mode][i]['minutes'] for mode in ('walk','car','transit')]
        cells = ''.join('<td>'+('to check' if v is None else f'{v:g} min')+'</td>' for v in values)
        rows.append('<tr><td>'+html.escape(names[origin['id']])+'</td>'+cells+'</tr>')
    def read_geo(name):
        return json.loads((output/name).read_text(encoding='utf-8'))
    data = {'cells':read_geo('inbound_cells.geojson'), 'points':read_geo('inbound_points.geojson'),
            'route':read_geo('route_transit.geojson'), 'destination':fixture['destination']}
    options = sorted({int(f['properties']['option']) for f in data['route']['features']
                      if f['properties']['transport_mode'] != 'TransportMode.WALK'})
    data['selected_option'] = options[0] if options else None
    primary = [f for f in data['route']['features'] if int(f['properties']['option']) == options[0]] if options else []
    def minutes(value):
        if value is None:
            return 'unknown'
        clock = value.split()[-1].split(':')
        return f'{int(clock[0])*60+int(clock[1])+float(clock[2])/60:.1f} min'
    def segment_text(feature):
        p = feature['properties']
        mode = {'TransportMode.WALK':'Walk','TransportMode.SUBWAY':'Subway','TransportMode.BUS':'Bus'}.get(p['transport_mode'],'Transit')
        route = (' line '+p['route_id']) if p['route_id'] else ''
        return mode+route+': '+minutes(p['travel_time'])+'; wait '+minutes(p['wait_time'])
    segments = ''.join('<li>'+html.escape(segment_text(f))+'</li>' for f in primary)
    payload = json.dumps(data,ensure_ascii=False).replace('<','\\u003c')
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dwellwise · local commute validation</title><link rel="stylesheet" href="assets/leaflet.css">
<style>body{font:16px/1.6 system-ui,sans-serif;color:#203d35;background:#f4f6f2;margin:0}main{max-width:1050px;margin:32px auto;padding:24px}h1{font-size:28px}.note{color:#54685f}section{background:white;padding:22px;border-radius:12px;margin:20px 0}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px;border-bottom:1px solid #dde5df}#map{height:480px;background:#e8ede8}button{padding:10px;border:1px solid #a4bdb1;border-radius:6px;background:white;color:#203d35;cursor:pointer}.badge{display:inline-block;background:#dcece3;padding:4px 12px;border-radius:16px}</style>
<main><span class="badge">Computed locally · 0 map API calls</span><h1>NYC commute-to-school validation</h1>
<p class="note">Synthetic test at public coordinates, not real listings. Median travel time over the 2026-11-23 08:00–08:10 (New York time) departure window.</p>
<section><h2>One destination, three modes compared</h2><table><thead><tr><th>Sample point</th><th>Walk</th><th>Drive</th><th>Transit + walk</th></tr></thead><tbody>ROWS</tbody></table>
<p class="note">Driving excludes live congestion. "To check" may mean outside coverage or beyond the 120-minute computation range; it does not mean within the limit.</p></section>
<section><h2>Where can you start from and reach school within 45 minutes?</h2><p>Green cells mean the transit time from the cell center is ≤45 minutes; the 1500 m sampling is only for area exploration. The blue line is one route with segments from the Brooklyn sample.</p>
<div id="map"></div><p><button id="tiles">Load the OSM base map (online)</button> <span class="note">By default only local results are shown, with no tile network requests.</span></p>
<p class="note">Transit coverage: NYC subway + Manhattan buses; buses in other boroughs, PATH, commuter rail and so on are not included. Each listing must have its own travel time computed.</p></section>
<section><h2>Segments of one transit trip</h2><p class="note">This is one feasible trip and may differ from the window's median time.</p><ol>SEGMENTS</ol></section>
<p class="note">Sources: © OpenStreetMap contributors (BBBike extract), MTA static GTFS. No real-time delays; this page calls no model and does not change the requirements contract.</p></main>
<script src="assets/leaflet.js"></script><script>const data=PAYLOAD;
const map=L.map('map').setView([40.74,-73.98],12);
const cells=L.geoJSON(data.cells,{style:{color:'#6a9a7b',weight:1,fillOpacity:.22}}).addTo(map);
L.geoJSON(data.points,{pointToLayer:(f,ll)=>L.circleMarker(ll,{radius:3,color:f.properties.status==='within_limit'?'#287548':'#aaa'})}).addTo(map);
L.geoJSON(data.route,{filter:f=>Number(f.properties.option)===data.selected_option,style:{color:'#2367ac',weight:4}}).addTo(map);
L.circleMarker([data.destination.lat,data.destination.lon],{radius:7,color:'#bb552e'}).bindTooltip('School destination').addTo(map);
if(cells.getBounds().isValid())map.fitBounds(cells.getBounds());
document.querySelector('#tiles').onclick=function(){L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(map);this.disabled=true;this.textContent='Online base map on';};
</script></html>'''
    page = page.replace('ROWS',''.join(rows)).replace('SEGMENTS',segments).replace('PAYLOAD',payload)
    (output/'report.html').write_text(page,encoding='utf-8')
    return output/'report.html'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run',type=Path)
    print(render(parser.parse_args().run))
