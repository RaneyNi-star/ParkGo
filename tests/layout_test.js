// Pure rendering regression tests: node tests/layout_test.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../web/js/app.js'), 'utf8');
const state = {
  user: {user_id: 1}, filters: {}, selectedFloor: 0,
  zones: [
    {zone_id: 1, zone_name: 'A区·东侧', floor_level: 0},
    {zone_id: 2, zone_name: 'A区·西侧', floor_level: -2},
    {zone_id: 4, zone_name: 'A区·另一区域', floor_level: 0},
    {zone_id: 3, zone_name: '新区域<script>', floor_level: 0},
  ],
  allSpaces: [],
};
const slot = (id, zone, floor, no, type = 'normal') => ({
  space_id: id, zone_id: zone, floor_level: floor, space_no: no,
  space_type: type, status: 'free', hourly_rate: 5,
});
state.allSpaces = Array.from({length: 13}, (_, i) => slot(i + 1, 1, 0, 'A' + (i + 1)));
state.allSpaces.push(slot(20, 4, 0, '西01', 'vip'), slot(21, 2, -2, 'B201'));
const ctx = vm.createContext({state, Number, String, Set,
  esc: value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  money: n => '¥' + n, maskPlate: s => s,
  SPACE_STATUS: {free:'空闲'}, SPACE_TYPE: {normal:'普通', vip:'VIP'},
});
vm.runInContext(source.slice(source.indexOf('function floorLabel('), source.indexOf('function statCard(')), ctx);
vm.runInContext(source.slice(source.indexOf('function spaceTile('), source.indexOf('/* ---- 预约弹窗')), ctx);
const run = code => vm.runInContext(code, ctx);
run('syncFloorSelection()');
let html = run('renderSpaceGrid()');
assert.equal((html.match(/data-space-zone=/g) || []).length, 3, 'same-prefix regions must remain separate; empty region must appear');
assert.equal((html.match(/data-act="open-reserve"/g) || []).length, 14);
assert.equal((html.match(/class="space free"/g) || []).length, 14, 'all spaces must appear without a diagram size limit');
assert(html.indexOf('A2</div>') < html.indexOf('A10</div>'), 'natural number ordering');
assert(html.includes('新区域&lt;script&gt;') && !html.includes('<script>'));
state.filters.type = 'vip';
run('syncFloorSelection()');
html = run('renderSpaceGrid()');
assert.equal(state.spaces.length, 1);
assert.equal((html.match(/class="space free"/g) || []).length, 1, 'grid only contains matching spaces');
state.filters = {};
state.selectedFloor = -2;
run('syncFloorSelection()');
html = run('renderSpaceGrid()');
assert.equal((html.match(/data-act="open-reserve"/g) || []).length, 1);
assert(html.includes('B201') && !html.includes('A1</div>'));
state.filters.zone_id = '3';
run('syncFloorSelection()');
assert.equal(state.selectedFloor, 0, 'empty region falls back to ground');
assert(run('renderSpaceGrid()').includes('本区域尚未添加车位'));
state.filters.zone_id = '2';
state.allSpaces = state.allSpaces.filter(sp => sp.space_id !== 21);
run('syncFloorSelection()');
assert.equal(state.selectedFloor, -2, 'empty zone retains its configured floor');
assert(run('renderSpaceGrid()').includes('本区域尚未添加车位'));
console.log('PASS: floor isolation, same-prefix regions, empty regions, unlimited grid size, natural ordering, escaped names, grid filtering, deleted-floor fallback');

assert(!source.includes('renderParkingMap') && !source.includes('space-view'), 'diagram and view switch have been removed');
