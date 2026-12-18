// Run with node tests/route-speed.cjs. All points are synthetic.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const src = fs.readFileSync('custom_components/family_locator/frontend/family-locator.js', 'utf8');
const code = src.slice(src.indexOf('  function formatRouteSpeed'), src.indexOf('  function detectTrips'));
const {routeScale, speedLines, nearestRoad, parseZones} = require('node:vm').runInNewContext(
  code + '\n({routeScale,speedLines,nearestRoad,parseZones})',
  {U:{metric:true}, LOC:()=> 'en', tr:x=>x, esc:x=>x, spdU:()=> 'km/h', mi:(a,b)=>Math.abs(a.lon-b.lon)}
);
assert.equal(parseZones('30,55,50,130'), null);
const scale = routeScale([], parseZones('30,55,80,130'));
assert.deepEqual([30,55,80,130,131].map(n=>scale.color({spd:n/3.6})),
  ['#16bf66','#facc15','#ff851b','#ef3038','#a855f7']);
assert.equal(scale.color({spd:null}), '#94a3b8');
const pts = [0,1,2].map(lon=>({lon,lat:0,t:lon*1000,spd:10}));
assert.match(routeScale([pts]).legend, /linear-gradient/);
const lines = speedLines(pts,pts.map(p=>[p.lon,0]),scale.color);
const map = {project:([x,y])=>({x:x*30,y}),unproject:p=>p,queryRenderedFeatures:()=>lines};
assert.equal(nearestRoad(map,{x:40,y:1}).time, 2000);
assert.equal(nearestRoad(map,{x:20,y:1}).time, 1000);
assert.equal(nearestRoad(map,{x:40,y:1}).speed, 36);
assert.equal(nearestRoad(map,{x:40,y:20}), null);
assert.equal(scale.color({spd:-1}), '#94a3b8');
assert.equal(scale.color({spd:0}), '#16bf66');
assert.equal(parseZones('').length, 0);
assert.equal(parseZones('0, 55, 80, 130'), null);
assert.equal(speedLines([], [], scale.color).length, 0);
const mixed = speedLines([{lon:0,lat:0,t:0,spd:0},{lon:1,lat:0,t:1000,spd:null}], [[0,0],[1,0]], scale.color);
assert.equal(mixed[0].properties.kmh, -1);
assert.equal(mixed[0].properties.color, '#94a3b8');
