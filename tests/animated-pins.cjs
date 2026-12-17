// node tests/animated-pins.cjs
const assert = require('node:assert/strict');
const src = require('node:fs').readFileSync('custom_components/family_locator/frontend/family-locator.js', 'utf8');
let now = 0, reduced = false, callback;
const Card = require('node:vm').runInNewContext(
  '(class {' + src.slice(src.indexOf('    _movePin('), src.indexOf('    // People at the same spot:')) + '})',
  { performance: {now: () => now}, document: {hidden:false},
    window: {matchMedia: () => ({matches: reduced})},
    requestAnimationFrame: fn => { assert(!callback); callback = fn; return 1; } }
);
const card = new Card();
let spreads = 0;
card._spread = () => spreads++;
const pin = lng => ({
  pos: {lng, lat:0},
  getLngLat() { return this.pos; },
  setLngLat([lng, lat]) { this.pos = {lng, lat}; },
});
function step(time) {
  const fn = callback;
  callback = null;
  fn(now = time);
}
const a = pin(0), b = pin(179);
card._movePin('a', a, 2, 4, true);
card._movePin('b', b, -179, 0, true);
step(325);
assert.deepEqual(a.pos, {lng:1, lat:2});
assert.equal(b.pos.lng, 180);
card._movePin('a', a, 2, 4, true); // same fix does not restart
card._movePin('b', b, 178, 0, true); // retarget from displayed point
step(650);
assert.deepEqual(a.pos, {lng:2, lat:4});
assert.equal(b.pos.lng, 179);
reduced = true;
step(660);
assert.equal(b.pos.lng, 178);
assert.equal(callback, null);
assert.equal(spreads, 1);
card._movePin('a', a, 5, 6, false);
assert.deepEqual(a.pos, {lng:5, lat:6});
