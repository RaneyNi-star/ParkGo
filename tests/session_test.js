// Regression: credentials stay within a tab, and changed permissions block stale forms.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/js/app.js'), 'utf8');
const apiSource = source.slice(source.indexOf('async function api('), source.indexOf('/* ---------------------------- Notices'));
const syncSource = source.slice(source.indexOf('let sessionSyncPromise'), source.indexOf('function showLogin('));
const storageSource = source.slice(source.indexOf('const TAB_SESSION_KEY'), source.indexOf('/* ============================ 1.'));
const response = (status, data) => ({status, ok:status >= 200 && status < 300, json:async () => data});

async function scenario(current, serverUser, mutationStatus = 200, prefix = '') {
  const calls = [];
  const storage = new Map([['parkgo-tab-session:' + (prefix.slice(1) || 'legacy'), 'test-tab-token']]);
  const context = {
    state:{user:current}, notices:[], API_PREFIX:prefix, PORTAL:prefix.slice(1),
    sessionStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
    fetch:async (url, options) => {
      calls.push({url, options});
      if (url === prefix + '/api/me') return serverUser ? response(200, {ok:true,data:{user:serverUser}}) : response(401, {ok:false});
      if (url === prefix + '/api/session/fork') return response(200, {ok:true,data:{user:serverUser,session_token:'independent-document-token'}});
      return response(mutationStatus, {ok:mutationStatus === 200, message:'仅管理员可用', data:{space_id:1}});
    },
  };
  context.showApp = user => { context.state.user = user; };
  context.showLogin = () => { context.state.user = null; };
  context.showNotice = message => context.notices.push(message);
  vm.createContext(context);
  vm.runInContext(storageSource + apiSource + syncSource, context);
  let error;
  try { await vm.runInContext("api('/api/admin/spaces', {method:'POST',body:{zone_id:1,space_no:'T01'}})", context); }
  catch (e) { error = e; }
  return {calls, context, error, storage};
}

(async () => {
  const admin = {user_id:1,role:'admin',username:'admin'};
  const owner = {user_id:2,role:'owner',username:'user1'};
  let result = await scenario(admin, admin);
  assert(!result.error);
  assert.equal(result.calls.filter(c => c.url === '/api/admin/spaces').length, 1);
  for (const current of [owner, {...admin,role:'owner'}, null]) {
    result = await scenario(admin, current);
    assert(result.error, 'changed account/role or logout must block old form');
    assert.equal(result.calls.filter(c => c.url === '/api/admin/spaces').length, 0);
    assert.equal(result.context.state.user?.role ?? null, current?.role ?? null);
  }
  result = await scenario(owner, owner, 403);
  assert.equal(result.error.status, 403, 'ordinary authorization failures must remain forbidden');
  result = await scenario(admin, admin, 200, '/admin');
  assert(!result.error);
  assert(result.calls.every(call => call.url.startsWith('/admin/api/')));
  assert(result.calls.every(call => call.options.credentials === 'omit'));
  assert(result.calls.every(call => call.options.headers.Authorization === 'Bearer test-tab-token'));
  const otherTab = await scenario(admin, admin, 200, '/admin');
  await vm.runInContext("api('/api/session/fork',{method:'POST'})", result.context);
  assert.equal(result.storage.get('parkgo-tab-session:admin'), 'independent-document-token');
  assert.equal(otherTab.storage.get('parkgo-tab-session:admin'), 'test-tab-token');
  await vm.runInContext("api('/api/logout',{method:'POST'})", result.context);
  assert(!result.storage.has('parkgo-tab-session:admin'));
  assert(otherTab.storage.has('parkgo-tab-session:admin'), 'logout must only clear this tab storage');
  result = await scenario(owner, owner, 403, '/owner');
  assert.equal(result.error.status, 403);
  assert(result.calls.every(call => call.url.startsWith('/owner/api/')));
  assert(!source.includes('new BroadcastChannel('), 'login/logout must not broadcast into other tabs');
  console.log('PASS: tab credentials, cookie omission, document session fork, isolated logout, permission checks');
})().catch(error => { console.error(error); process.exitCode = 1; });
