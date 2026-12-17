// Run with node tests/update-banner.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const src = fs.readFileSync('custom_components/family_locator/frontend/family-locator.js', 'utf8');
const start = src.indexOf('    _updateBanner() {');
let later = null;
const card = require('node:vm').runInNewContext('({' + src.slice(start,src.indexOf('\n    }',start)+6) + '})',
  {localStorage:{getItem:()=>later},esc:x=>x,tr:x=>x});
card._isAdmin = () => true;
card._update_info = () => ({update:true,latest:'2',installed:'1'});
for (const value of [undefined,false,'false']) {
  card._config = {hide_update_notification:value};
  assert.match(card._updateBanner(), /updbar/);
}
card._config.hide_update_notification = true;
assert.equal(card._updateBanner(), '');
card._config.hide_update_notification = false;
later = '2';
assert.equal(card._updateBanner(), '');
later = null;
card._isAdmin = () => false;
assert.equal(card._updateBanner(), '');
const info = src.indexOf('    _update_info() {');
const settings = require('node:vm').runInNewContext('({' + src.slice(info,src.indexOf('\n    }',info)+6) + '})');
settings._config = {hide_update_notification:true};
assert.equal(settings._update_info().hidden,true);
