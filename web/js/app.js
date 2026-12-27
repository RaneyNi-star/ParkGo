/* =====================================================================
   ParkGo · 智慧停车管理系统 前端逻辑（原生 JavaScript，无第三方依赖）
   结构：
     1. 工具函数（API / 格式化 / 提示弹窗 / 表单弹窗）
     2. 全局状态与常量文案
     3. 登录注册
     4. 车主端：智能推荐 / 车位总览 / 校区地图 / 我的预约 / 我的停车 / 我的车辆
     5. 管理端：数据概览 / 车位管理 / 区域管理 / 用户管理 / 预约记录 / 停车记录 / 操作日志 / 数据库对象
     6. 事件委托（data-act）与启动
   ===================================================================== */
'use strict';

const PORTAL = (window.location.pathname.match(/^\/(admin|owner)(?:\/|$)/) || [])[1] || '';
const API_PREFIX = PORTAL ? '/' + PORTAL : '';
const TAB_SESSION_KEY = 'parkgo-tab-session:' + (PORTAL || 'legacy');
let tabSessionToken = '';
try { tabSessionToken = sessionStorage.getItem(TAB_SESSION_KEY) || ''; } catch (e) { /* memory-only fallback */ }

function tabAuthHeaders() {
  return PORTAL && tabSessionToken ? { Authorization: 'Bearer ' + tabSessionToken } : {};
}
function saveTabSession(token) {
  tabSessionToken = token;
  try { sessionStorage.setItem(TAB_SESSION_KEY, token); } catch (e) { /* memory-only fallback */ }
}
function clearTabSession() {
  tabSessionToken = '';
  try { sessionStorage.removeItem(TAB_SESSION_KEY); } catch (e) { /* memory-only fallback */ }
}

/* ============================ 1. 工具函数 ============================ */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
const money = (n) => '¥' + Number(n || 0).toFixed(2);
const pad2 = (n) => String(n).padStart(2, '0');

/** 解析后端返回的 "YYYY-MM-DD HH:mm:ss" 时间字符串为时间戳 */
function parseDT(s) {
  if (!s) return 0;
  return new Date(String(s).replace(' ', 'T')).getTime();
}
/** 当前“服务器校准后”的时间戳 */
function nowTs() {
  return Date.now() + (state.serverOffset || 0);
}
function fmtHM(ts) {
  const d = new Date(ts);
  return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
}
function fmtDTShort(s) {
  if (!s) return '—';
  return String(s).slice(5, 16);
}

/** 前端展示层兜底脱敏：手机号 138****0001，车牌 鄂A****5（与数据库视图一致） */
function maskPhone(s) {
  const v = String(s ?? '').trim();
  return /^1[3-9]\d{9}$/.test(v) ? v.slice(0, 3) + '****' + v.slice(-4) : v;
}
function maskPlate(s) {
  const v = String(s ?? '').trim();
  return v.length >= 4 ? v.slice(0, 2) + '****' + v.slice(-1) : v;
}

function privacyIcon(visible = false) {
  return '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">' +
    '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>' +
    (visible ? '<path d="m3 3 18 18"/>' : '') + '</svg>';
}
function privacyButton() {
  return '<button type="button" class="privacy-toggle" data-act="toggle-private" aria-label="显示完整信息" title="显示完整信息" aria-pressed="false">' + privacyIcon() + '</button>';
}
function privateText(value, field, path) {
  const masked = field === 'phone' ? maskPhone(value) : maskPlate(value);
  if (!value || value === '—') return esc(value || '—');
  return '<span class="private-value" data-private-path="' + esc(path) + '" data-private-field="' + field + '"><span data-private-text>' + esc(masked) + '</span>' + privacyButton() + '</span>';
}
function privateInput(id, value, field, path, editable = false) {
  const masked = field === 'phone' ? maskPhone(value) : maskPlate(value);
  return '<span class="private-value private-input" data-private-path="' + esc(path) + '" data-private-field="' + field + '"' + (editable ? ' data-private-editable="true"' : '') + '>' +
    '<input type="text" id="' + id + '" value="' + esc(masked) + '" readonly required>' + privacyButton() + '</span>';
}
// Editable values are kept only while their input exists; never put plaintext in data attributes.
const privateEdits = new WeakMap();
function privateInputValue(input) {
  return privateEdits.get(input) ?? input.value.trim();
}
async function togglePrivate(button) {
  const root = button.closest('[data-private-path]');
  const target = root.querySelector('[data-private-text], input');
  const input = target.tagName === 'INPUT';
  const visible = button.getAttribute('aria-pressed') === 'true';
  const setValue = (value) => { if (input) target.value = value; else target.textContent = value; };
  if (visible) {
    const value = input ? target.value : target.textContent;
    if (input && root.dataset.privateEditable) privateEdits.set(target, value);
    setValue(root.dataset.privateField === 'phone' ? maskPhone(value) : maskPlate(value));
    if (input) target.readOnly = true;
  } else {
    button.disabled = true;
    try {
      const value = input && privateEdits.has(target) ? privateEdits.get(target) :
        (await api(root.dataset.privatePath))[root.dataset.privateField];
      if (!root.isConnected) return;
      setValue(value || '');
      if (input && root.dataset.privateEditable) { target.readOnly = false; privateEdits.delete(target); }
    } catch (e) { return; }
    finally { button.disabled = false; }
  }
  button.setAttribute('aria-pressed', String(!visible));
  button.title = button.ariaLabel = visible ? '显示完整信息' : '隐藏完整信息';
  button.innerHTML = privacyIcon(!visible);
}

/** 与数据库触发器一致的计费规则：15 分钟内免费，超出部分按小时向上取整 */
function feeCalc(rate, minutes) {
  if (minutes <= 15) return 0;
  return Math.round(Number(rate) * Math.ceil((minutes - 15) / 60) * 100) / 100;
}
function durationText(minutes) {
  if (minutes == null) return '—';
  const m = Math.max(0, Math.floor(minutes));
  const h = Math.floor(m / 60);
  if (h === 0) return m + ' 分钟';
  return h + ' 小时 ' + (m % 60) + ' 分钟';
}

async function api(path, { method = 'GET', body = null, silent = false } = {}) {
  if (method !== 'GET' && !['/api/login', '/api/register', '/api/logout', '/api/session/fork'].includes(path)) {
    if (await synchronizeSession()) {
      const err = new Error('登录账号或权限已发生变化，页面已同步，请使用当前账号重新操作；新增车位需要管理员登录');
      if (!silent) showNotice(err.message, 'warn');
      throw err;
    }
  }
  let res;
  try {
    res = await fetch(API_PREFIX + path, {
      method,
      credentials: PORTAL ? 'omit' : 'same-origin',
      headers: { ...tabAuthHeaders(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : null,
    });
  } catch (e) {
    const err = new Error('无法连接服务器，请确认后端已启动');
    if (!silent) showNotice(err.message, 'error');
    throw err;
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (res.status === 401 && path !== '/api/login') clearTabSession();
  if (res.status === 401 && path !== '/api/login' && path !== '/api/me') {
    showLogin();
  }
  if (res.status === 403 && await synchronizeSession()) {
    data = { ...data, message: '登录账号或权限已发生变化，页面已同步；管理员操作请重新登录管理员账号' };
  }
  if (!res.ok || !data || data.ok === false) {
    const err = new Error((data && data.message) || ('请求失败（HTTP ' + res.status + '）'));
    err.status = res.status;
    err.payload = data;
    if (!silent) showNotice(err.message, 'error');
    throw err;
  }
  if (data.data?.session_token) saveTabSession(data.data.session_token);
  if (path === '/api/logout') clearTabSession();
  return data.data;
}

/* ---------------------------- Notices ---------------------------- */
const noticeQueue = [];
let noticeOpen = false;
function showNotice(msg, type = 'success') {
  noticeQueue.push({msg, type});
  showNextNotice();
}
function showNextNotice() {
  if (noticeOpen || !noticeQueue.length) return;
  noticeOpen = true;
  const {msg, type} = noticeQueue.shift();
  const dialog = document.createElement('dialog');
  dialog.className = 'notice-dialog ' + type;
  dialog.setAttribute('role', 'alertdialog');
  dialog.setAttribute('aria-label', type === 'error' ? '操作失败' : type === 'warn' ? '提示' : '操作提示');
  dialog.innerHTML = '<h3>' + (type === 'error' ? '操作失败' : type === 'warn' ? '请注意' : '操作提示') + '</h3><p>' + esc(msg) + '</p><div class="notice-actions"><button type="button" class="btn primary">确定</button></div>';
  dialog.querySelector('button').addEventListener('click', () => dialog.close());
  dialog.addEventListener('keydown', e => { if (e.key === 'Escape') e.stopPropagation(); });
  dialog.addEventListener('close', () => { dialog.remove(); noticeOpen = false; showNextNotice(); }, {once:true});
  document.body.appendChild(dialog);
  dialog.showModal();
}

/* ---------------------------- Modal ---------------------------- */
function openModal({ title, sub = '', body = '', foot = '', wide = false, cls = '', onOk = null, formId = 'modalForm' }) {
  state.modalOk = onOk;
  const modalFoot = foot ? foot.replace(/type="submit"/g, 'type="submit" form="' + formId + '"') : '';
  $('#modalRoot').innerHTML =
    '<div class="modal-mask" data-act="modal-mask">' +
      '<div class="modal' + (wide ? ' wide' : '') + (cls ? ' ' + cls : '') + '">' +
        '<div class="modal-head"><div><h3>' + title + '</h3>' + (sub ? '<p>' + sub + '</p>' : '') + '</div>' +
          '<button type="button" class="modal-x" data-act="close-modal" aria-label="关闭">×</button></div>' +
        '<form id="' + formId + '" class="modal-body" autocomplete="off">' + body + '</form>' +
        (modalFoot ? '<div class="modal-foot">' + modalFoot + '</div>' : '') +
      '</div>' +
    '</div>';
  const form = $('#modalRoot #' + formId);
  if (form) {
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      if (state.modalOk && !state.modalBusy) {
        state.modalBusy = true;
        Promise.resolve(state.modalOk()).finally(() => { state.modalBusy = false; });
      }
    });
    const first = form.querySelector('input:not([type=hidden]):not([type=radio]), select');
    if (first) setTimeout(() => first.focus(), 30);
  }
}
function closeModal() {
  $('#modalRoot').innerHTML = '';
  state.modalOk = null;
  state.modalBusy = false;
}
function confirmModal({ title, html, okText = '确认', okClass = 'primary', onOk }) {
  openModal({
    title,
    body: '<div class="modal-note" style="margin-bottom:4px">' + html + '</div>',
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn ' + okClass + '">' + okText + '</button>',
    onOk,
  });
}

/* ============================ 2. 状态与文案 ============================ */
const state = {
  user: null,
  tab: null,
  zones: [],
  summary: null,
  spaces: [],
  allSpaces: [],
  selectedFloor: 0,
  vehicles: [],
  myRes: [],
  myParking: { active: [], history: [] },
  admin: {},
  filters: {},
  serverOffset: 0,
  ticker: null,
  modalOk: null,
  modalBusy: false,
  editing: {},
  map: { zones: [], cfg: null, placing: null, freeSpaces: [] },
  recommendation: null,
  recVehicle: null,
};

const SPACE_STATUS = { free: '空闲', reserved: '已预约', occupied: '占用中', maintenance: '维护中' };
const SPACE_TYPE = { normal: '普通车位', new_energy: '新能源', accessible: '无障碍', vip: 'VIP 车位' };
const RES_STATUS = { pending: '待使用', used: '已核销', cancelled: '已取消', expired: '已过期' };
const REC_STATUS = { parking: '停车中', finished: '已结束' };
const PAY_STATUS = { unpaid: '待支付', paid: '已支付' };
const VEH_TYPE = { normal: '燃油车', new_energy: '新能源' };
const ACTION_LABEL = {
  RESERVE: '预约成功', CANCEL: '取消预约', EXPIRE: '预约超时', RES_USE: '预约核销',
  OCCUPY: '入场占用', EXIT: '离场结算', SPACE_STATUS: '车位状态变更',
};

const NAV = {
  owner: [
    { key: 'recommend', label: '智能推荐', icon: 'spark' },
    { key: 'spaces', label: '车位总览', icon: 'grid' },
    { key: 'map', label: '校区地图', icon: 'map' },
    { key: 'reservations', label: '我的预约', icon: 'calendar' },
    { key: 'parking', label: '我的停车', icon: 'car' },
    { key: 'vehicles', label: '我的车辆', icon: 'tag' },
    { key: 'profile', label: '个人资料', icon: 'user' },
  ],
  admin: [
    { key: 'dashboard', label: '数据概览', icon: 'chart' },
    { key: 'admin-spaces', label: '车位管理', icon: 'grid' },
    { key: 'admin-map', label: '校区地图', icon: 'map' },
    { key: 'admin-zones', label: '区域管理', icon: 'pin' },
    { key: 'admin-users', label: '用户管理', icon: 'users' },
    { key: 'admin-res', label: '预约记录', icon: 'calendar' },
    { key: 'admin-rec', label: '停车记录', icon: 'list' },
    { key: 'admin-logs', label: '操作日志', icon: 'log' },
    { key: 'admin-db', label: '数据库对象与权限', icon: 'db' },
    { key: 'profile', label: '个人资料', icon: 'user' },
  ],
};

const TAB_HEAD = {
  'recommend': ['智能推荐', '不用逐个翻找车位：按车型匹配、历史偏好、实时余位与价格直接为你推荐，一键预约；想自己挑时再看详细车位'],
  'spaces': ['车位总览', '实时查看各区域剩余车位，在线预约或直接占用车位'],
  'map': ['校区地图', '鉴湖校区停车场分布：标记颜色表示实时空闲率，点击标记查看空闲车位并预约'],
  'reservations': ['我的预约', '查看预约倒计时，可取消预约或凭预约直接入场占用'],
  'parking': ['我的停车', '当前占用车位的实时计费与离场结算，以及历史停车记录'],
  'vehicles': ['我的车辆', '绑定并管理本人名下车辆，预约和入场时选择对应车辆'],
  'dashboard': ['数据概览', '车位使用率、营收统计与在停车辆实时监控'],
  'admin-spaces': ['车位管理', '管理车位信息和使用状态'],
  'admin-map': ['校区地图', '维护各区域的地图坐标：新增停车场填经纬度或在地图上点选即可自动落点'],
  'admin-zones': ['区域管理', '维护停车区域信息，新增区域将自动出现在车位分布中'],
  'admin-users': ['用户管理', '管理账号角色、启用状态、信用分与密码重置'],
  'admin-res': ['预约记录', '全部用户的预约单及状态'],
  'admin-rec': ['停车记录', '全部停车（占用）记录与费用明细'],
  'admin-logs': ['操作日志', '查看操作记录'],
  'admin-db': ['数据库对象与权限', '表、视图、存储过程、触发器、事件、账号授权与备份'],
  'profile': ['个人资料', '查看与修改本人的真实姓名、手机号和登录密码'],
};

const ICONS = {
  spark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.3L19 10l-5.1 1.7L12 17l-1.9-5.3L5 10l5.1-1.7L12 3z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/></svg>',
  grid: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/></svg>',
  calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18M8 15h3"/></svg>',
  car: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 16l1.6-5.2A2 2 0 0 1 8.5 9h7a2 2 0 0 1 1.9 1.8L19 16"/><rect x="3" y="15" width="18" height="4.5" rx="1.8"/><circle cx="7.5" cy="19.5" r="1.3"/><circle cx="16.5" cy="19.5" r="1.3"/><path d="M9 9V6.5h6V9"/></svg>',
  tag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20.6 13.2l-7.4 7.4a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.4a2 2 0 0 1 0 2.8z"/><circle cx="7.8" cy="7.8" r="1.4"/></svg>',
  chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>',
  pin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21s7-5.5 7-11a7 7 0 1 0-14 0c0 5.5 7 11 7 11z"/><circle cx="12" cy="10" r="2.6"/></svg>',
  map: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4 3 6.5v13L9 17l6 3 6-2.5v-13L15 7 9 4z"/><path d="M9 4v13M15 7v13"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="3.4"/><path d="M2.6 20a6.4 6.4 0 0 1 12.8 0"/><path d="M16 4.8a3.4 3.4 0 0 1 0 6.4M18 20a6.4 6.4 0 0 0-2.2-4.8"/></svg>',
  list: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>',
  log: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg>',
  db: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/><path d="M4 11.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/></svg>',
  user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>',
  wrench: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a4.2 4.2 0 0 0-5.5 5.3L3.6 17.2a1.6 1.6 0 0 0 2.3 2.3l5.6-5.6a4.2 4.2 0 0 0 5.3-5.5l-2.5 2.5-2.3-.6-.6-2.3z"/></svg>',
};

/* ============================ 3. 登录 / 注册 ============================ */
function clearSessionData() {
  state.vehicles = [];
  state.myRes = [];
  state.myParking = { active: [], history: [] };
  state.spaces = [];
  state.allSpaces = [];
  state.admin = {};
  state.summary = null;
  state.map = { zones: [], cfg: null, placing: null, freeSpaces: [] };
  state.recommendation = null;
  state.recVehicle = null;
}

let sessionSyncPromise = null;
async function synchronizeSession(notify = false) {
  if (sessionSyncPromise) return sessionSyncPromise;
  sessionSyncPromise = (async () => {
    try {
      const response = await fetch(API_PREFIX + '/api/me', { credentials: PORTAL ? 'omit' : 'same-origin', headers: tabAuthHeaders(), cache: 'no-store' });
      if (response.status === 401) {
        clearTabSession();
        const changed = !!state.user;
        if (changed) { showLogin(); if (notify) showNotice('登录状态已改变，请重新登录', 'warn'); }
        return changed;
      }
      if (!response.ok) return false;
      const data = await response.json();
      const current = data.data?.user;
      if (!data.ok || !current) return false;
      const changed = !state.user || Number(current.user_id) !== Number(state.user.user_id) || current.role !== state.user.role;
      if (changed) {
        showApp(current);
        if (notify) showNotice('登录账号已切换为 ' + current.username + '，页面已同步', 'warn');
      }
      return changed;
    } catch (e) { return false; }
  })();
  try { return await sessionSyncPromise; }
  finally { sessionSyncPromise = null; }
}

function showLogin() {
  stopTicker();
  clearSessionData();
  state.user = null;
  $('#appView').hidden = true;
  $('#loginView').hidden = false;
  closeModal();
}

function showApp(user) {
  if (!state.user || Number(state.user.user_id) !== Number(user.user_id) || state.user.role !== user.role) {
    clearSessionData();
    closeModal();
  }
  state.user = user;
  $('#loginView').hidden = true;
  $('#appView').hidden = false;
  // 顶部用户信息
  $('#userName').textContent = user.real_name + '（' + user.username + '）';
  $('#userRole').textContent = user.role === 'admin' ? '系统管理员' : '认证车主';
  $('#avatar').textContent = (user.real_name || user.username || 'U').slice(0, 1);
  const pill = $('#creditPill');
  if (user.role === 'admin') {
    pill.hidden = true;
  } else {
    pill.hidden = false;
    pill.textContent = '信用分 ' + user.credit_score;
    pill.classList.toggle('low', Number(user.credit_score) < 80);
  }
  renderNav();
  switchTab(user.role === 'admin' ? 'dashboard' : 'recommend');
}

function renderNav() {
  const items = NAV[state.user.role] || [];
  const groups = state.user.role === 'admin'
    ? [['业务管理', items.filter((it) => !['admin-db', 'profile'].includes(it.key))],
       ['系统设置', items.filter((it) => ['admin-db', 'profile'].includes(it.key))]]
    : [['车位与业务', items.filter((it) => it.key !== 'profile')],
       ['账户设置', items.filter((it) => it.key === 'profile')]];
  $('#nav').innerHTML = groups.map(([title, list]) =>
    '<div class="nav-group">' + title + '</div>' + list.map((it) =>
      '<button type="button" class="nav-item' + (state.tab === it.key ? ' active' : '') + '" data-act="nav" data-tab="' + it.key + '">' +
        ICONS[it.icon] + '<span>' + it.label + '</span></button>'
    ).join('')
  ).join('');
}

/* ============================ 4. 车主端页面 ============================ */

/* ---------------------------- 4.0 智能推荐 ---------------------------- */
async function loadRecommendation() {
  const qs = state.recVehicle ? '?vehicle_id=' + encodeURIComponent(state.recVehicle) : '';
  const d = await api('/api/recommendations' + qs);
  state.serverOffset = parseDT(d.server_time) - Date.now();
  state.recommendation = d;
  if (state.tab === 'recommend') renderRecommendation();
}

function recBlockText(reason) {
  return reason === 'parking' ? '停车中，离场后可预约'
    : reason === 'pending' ? '有待使用预约'
    : reason === 'no_vehicle' ? '请先绑定车辆'
    : '暂不可预约';
}

function recVehicleLine(rec) {
  if (!rec.vehicle_id) return '<span class="muted">尚未绑定车辆</span>';
  return privateText(rec.plate_no, 'plate_no', '/api/vehicles/' + rec.vehicle_id + '/private') +
    ' <span class="tag ' + esc(rec.vehicle_type) + '">' + (VEH_TYPE[rec.vehicle_type] || '') + '</span>' +
    (rec.brand ? ' <span class="muted">' + esc(rec.brand) + '</span>' : '');
}

function recPendingHtml(p) {
  const deadline = nowTs() + Math.max(0, Number(p.remain_seconds || 0)) * 1000;
  return '<div class="card rec-pending">' +
    '<div class="rec-pending-main">' +
      '<span class="rec-pending-tag">待使用预约</span>' +
      '<h3>' + esc(p.zone_name) + ' · <span class="mono">' + esc(p.space_no) + '</span></h3>' +
      '<div class="muted">' + floorLabel(p.floor_level) + ' · ' + (SPACE_TYPE[p.space_type] || '') +
        ' · 车辆 ' + privateText(p.plate_no, 'plate_no', '/api/vehicles/' + p.vehicle_id + '/private') +
        (p.brand ? ' ' + esc(p.brand) : '') + '</div>' +
    '</div>' +
    '<div class="rec-pending-side">' +
      '<div class="rec-countdown">剩余保留时间 <b class="mono" data-deadline="' + deadline + '">--:--</b></div>' +
      '<div class="rec-pending-actions">' +
        '<button class="btn warn" data-act="enter-reserved" data-space="' + p.space_id + '" data-vehicle="' + p.vehicle_id + '" data-res="' + p.res_id + '">立即入场占用</button>' +
        '<button class="btn danger" data-act="cancel-res" data-id="' + p.res_id + '" data-space="' + esc(p.space_no) + '">取消预约</button>' +
      '</div>' +
    '</div>' +
  '</div>';
}

function renderRecommendation() {
  const d = state.recommendation;
  if (!d) return;
  const p = d.profile || {};
  const vehicles = p.vehicles || [];
  const rec = d.recommendation;
  const alts = d.alternatives || [];
  const active = d.active || [];
  const pending = d.pending;
  const canRes = !!d.can_reserve;
  const blockTxt = recBlockText(d.block_reason);
  const parts = [];

  // 顶部工具条
  const vehicleSelect = vehicles.length > 1
    ? '<label class="rec-vehicle-select"><span>按车辆推荐</span><select id="recVehicleSelect">' +
        vehicles.map((v) => {
          const selected = Number(v.vehicle_id) === Number(state.recVehicle || p.selected_vehicle_id);
          return '<option value="' + v.vehicle_id + '"' + (selected ? ' selected' : '') + '>' +
            esc(v.plate_no) + ' · ' + (VEH_TYPE[v.vehicle_type] || '') + (v.brand ? ' · ' + esc(v.brand) : '') + '</option>';
        }).join('') + '</select></label>'
    : '';
  parts.push(
    '<div class="card card-pad rec-top">' +
      '<div class="rec-top-text"><span class="rec-kicker">✨ 智能推荐</span>' +
        '<h3>根据你的车辆与实时余位，直接选好车位</h3>' +
        '<p class="muted">不用逐个翻找：确认推荐即可一键预约；想自己挑选时再点「查看详细车位」。</p></div>' +
      '<div class="rec-top-actions">' + vehicleSelect +
        '<button class="btn sm" data-act="rec-refresh">重新推荐</button>' +
        '<button class="btn sm" data-act="nav" data-tab="spaces">查看详细车位 →</button></div>' +
    '</div>');

  if (!vehicles.length) {
    parts.push('<div class="card card-pad rec-bind">' +
      '<div><b>还没有绑定车辆</b><span class="muted"> — 绑定后系统会按燃油/新能源车型精准匹配（新能源车优先充电位），并支持一键预约。</span></div>' +
      '<button class="btn primary sm" data-act="nav" data-tab="vehicles">＋ 绑定车辆</button></div>');
  }

  if (pending) {
    parts.push(recPendingHtml(pending));
    if (active.length) parts.push(recActiveHtml(active[0]));
    parts.push('<div class="card rec-locked">' +
      '<div><b>当前有待使用的预约</b><span class="muted"> — 同一时间只能保留 1 个待使用预约；入场占用或取消后，系统会重新为你推荐车位。</span></div>' +
      '<div class="rec-locked-actions">' +
        '<button class="btn sm" data-act="nav" data-tab="reservations">查看我的预约</button>' +
        '<button class="btn sm" data-act="nav" data-tab="spaces">查看详细车位</button>' +
      '</div></div>');
    parts.push(recHowHtml(d));
    $('#view').innerHTML = parts.join('');
    startTicker();
    return;
  }

  if (!pending && active.length) parts.push(recActiveHtml(active[0]));

  if (!rec) {
    parts.push('<div class="card rec-empty"><div class="empty"><span class="big">🅿️</span>' +
      '<b>当前暂无可推荐的空闲车位</b>' +
      '<p class="muted" style="margin-top:6px">' + esc(d.no_space_reason || '') + '</p>' +
      '<div style="margin-top:14px"><button class="btn primary" data-act="nav" data-tab="spaces">查看详细车位</button></div>' +
      '</div></div>');
    parts.push(recHowHtml(d));
    $('#view').innerHTML = parts.join('');
    startTicker();
    return;
  }

  // 主推荐
  let primaryBtn;
  if (!rec.vehicle_id) {
    primaryBtn = '<button class="btn primary lg" data-act="nav" data-tab="vehicles">先绑定车辆</button>';
  } else if (!canRes) {
    primaryBtn = '<button class="btn primary lg" disabled title="' + esc(blockTxt) + '">' + esc(blockTxt) + '</button>';
  } else {
    primaryBtn = '<button class="btn primary lg" data-act="rec-reserve" data-idx="0">一键预约</button>';
  }
  const reasonsHtml = (rec.reasons || []).map((r) =>
    '<div class="rec-reason"><span class="rec-reason-ico">✓</span><div><b>' + esc(r.title) + '</b><span>' + esc(r.detail) + '</span></div></div>').join('');
  parts.push(
    '<div class="card rec-hero">' +
      '<div class="rec-hero-head">' +
        '<span class="rec-badge">✨ ' + esc(rec.match_level) + '</span>' +
        '<div class="rec-score"><span>综合匹配度</span><b>' + Math.round(rec.score) + '</b><small>/100</small></div>' +
      '</div>' +
      '<div class="rec-hero-body">' +
        '<div class="rec-zone-mark">' + esc(rec.zone_code || 'P') + '</div>' +
        '<div class="rec-main">' +
          '<div class="rec-title-row"><h3>' + esc(rec.zone_name) + '</h3><span class="rec-space-pill">' + esc(rec.space_no) + '</span></div>' +
          '<div class="rec-meta">' + floorLabel(rec.floor_level) + ' · ' + (SPACE_TYPE[rec.space_type] || esc(rec.space_type)) +
            ' · <b>' + money(rec.hourly_rate) + '/小时</b> · 空闲 ' + rec.free_cnt + '/' + rec.total_cnt + '（' + rec.free_rate + '%）</div>' +
          '<div class="rec-loc">📍 ' + esc(rec.location_desc || '校区内') + '</div>' +
          '<div class="rec-vehicle-line">推荐车辆：' + recVehicleLine(rec) + '</div>' +
        '</div>' +
        '<div class="rec-cta">' + primaryBtn +
          '<button class="btn" data-act="nav" data-tab="spaces">查看详细车位</button></div>' +
      '</div>' +
      '<div class="rec-reasons">' + reasonsHtml + '</div>' +
      '<div class="rec-breakdown">评分构成：车型匹配 ' + rec.breakdown.fit + ' / 40 · 历史偏好 ' + rec.breakdown.history +
        ' / 20 · 余位充足 ' + rec.breakdown.availability + ' / 25 · 价格 ' + rec.breakdown.price + ' / 15</div>' +
    '</div>');

  // 备选方案
  if (alts.length) {
    const altsHtml = alts.map((a, i) => {
      let btn;
      if (!a.vehicle_id) btn = '<button class="btn sm" data-act="nav" data-tab="vehicles">绑定车辆后可预约</button>';
      else if (canRes) btn = '<button class="btn primary sm" data-act="rec-reserve" data-idx="' + (i + 1) + '">预约这个</button>';
      else btn = '<button class="btn primary sm" disabled>' + esc(blockTxt) + '</button>';
      return '<div class="card rec-alt">' +
        '<div class="rec-alt-top">' +
          '<div class="rec-zone-mark sm">' + esc(a.zone_code || 'P') + '</div>' +
          '<div class="rec-alt-title"><b>' + esc(a.zone_name) + '</b><span class="muted">' + floorLabel(a.floor_level) + ' · ' + (SPACE_TYPE[a.space_type] || '') + '</span></div>' +
          '<span class="rec-alt-score">' + Math.round(a.score) + '<small>分</small></span>' +
        '</div>' +
        '<div class="rec-alt-space"><span class="rec-space-pill sm">' + esc(a.space_no) + '</span><span class="rec-rate">' + money(a.hourly_rate) + '/小时</span>' +
          '<span class="muted">空闲 ' + a.free_cnt + '/' + a.total_cnt + '</span></div>' +
        '<ul class="rec-alt-reasons">' + (a.reasons || []).slice(0, 3).map((r) => '<li><b>' + esc(r.title) + '</b> ' + esc(r.detail) + '</li>').join('') + '</ul>' +
        '<div class="rec-alt-foot">' + btn + '</div>' +
      '</div>';
    }).join('');
    parts.push('<div class="rec-alts-head"><h3>备选方案</h3><span class="muted">没看中主推荐？也可以从备选里直接预约</span></div>' +
      '<div class="rec-alts">' + altsHtml + '</div>');
  }

  parts.push(recHowHtml(d));
  $('#view').innerHTML = parts.join('');
  startTicker();
}

function recActiveHtml(a) {
  return '<div class="card card-pad rec-active">' +
    '<div><b>车辆 ' + privateText(a.plate_no, 'plate_no', '/api/parking/' + a.record_id + '/plate') +
      ' 正在 ' + esc(a.zone_name) + ' ' + esc(a.space_no) + ' 车位停放</b>' +
      '<span class="muted"> · 已停 ' + durationText(a.parked_minutes) + ' · 预估费用 ' + money(a.estimated_fee) +
      ' · 正在停车期间不能新建预约，离场后可一键预约</span></div>' +
    '<button class="btn primary sm" data-act="nav" data-tab="parking">查看并结算 →</button></div>';
}

function recHowHtml(d) {
  const days = (d.profile && d.profile.history && d.profile.history.days) || 180;
  const h = (d.profile && d.profile.history) || {};
  const historyText = h.top_zone_name
    ? '你近 ' + days + ' 天内共 ' + h.total + ' 次预约/停车，其中 ' + esc(h.top_zone_name) + ' 最多（' + h.top_cnt + ' 次）。'
    : '暂无历史记录，首次推荐按车型、余位与价格综合计算。';
  return '<div class="card rec-how"><b>推荐说明</b>' +
    '<span>综合评分满分 100 = 车型与设施匹配 40 + 历史偏好 20 + 余位充足度 25 + 价格 15，基于实时余位与你的车辆计算；无障碍/VIP 车位仅在普通车位不足时兜底。' +
    ' ' + historyText + '推荐结果仅供参考，可随时点「查看详细车位」自行挑选。</span></div>';
}

function openRecommendReserveModal(idx) {
  const d = state.recommendation;
  if (!d) return;
  const list = d.recommendation ? [d.recommendation, ...(d.alternatives || [])] : [];
  const rec = list[Number(idx) || 0];
  if (!rec) return;
  if (d.pending) { showNotice('您已有待使用的预约，请先取消或完成入场', 'warn'); return; }
  if ((d.active || []).length) { showNotice('您有正在停车的记录，请先离场再预约', 'warn'); return; }
  if (!rec.vehicle_id) { showNotice('请先绑定车辆后再预约', 'warn'); switchTab('vehicles'); return; }
  const vehicles = (d.profile && d.profile.vehicles) || [];
  const usable = vehicles.filter((v) => !(rec.space_type === 'new_energy' && v.vehicle_type !== 'new_energy'));
  if (!usable.length) { showNotice('该车位为新能源专用车位，请先绑定新能源车辆', 'warn'); return; }
  const defaultVid = Number(rec.vehicle_id);
  const body =
    '<div class="rec-modal-card">' +
      '<div class="rec-modal-zone"><span class="rec-zone-mark sm">' + esc(rec.zone_code || 'P') + '</span>' +
        '<div><b>' + esc(rec.zone_name) + '</b><span class="muted">' + floorLabel(rec.floor_level) + ' · ' + esc(rec.location_desc || '') + '</span></div>' +
        '<span class="rec-space-pill">' + esc(rec.space_no) + '</span></div>' +
      '<div class="rec-modal-facts"><span>' + (SPACE_TYPE[rec.space_type] || '') + '</span><span>' + money(rec.hourly_rate) + '/小时</span>' +
        '<span>当前空闲 ' + rec.free_cnt + '/' + rec.total_cnt + '</span></div>' +
    '</div>' +
    '<div class="modal-note">已由智能推荐为你选中该车位，直接确认即可完成预约；也可以更换车辆或保留时长。</div>' +
    '<div class="field"><label>预约车辆</label><div class="vehicle-pick">' +
      usable.map((v) =>
        '<label class="vehicle-opt"><input type="radio" name="recVehicle" value="' + v.vehicle_id + '"' + (Number(v.vehicle_id) === defaultVid ? ' checked' : '') + '>' +
        '<span class="vp-plate">' + privateText(v.plate_no, 'plate_no', '/api/vehicles/' + v.vehicle_id + '/private') + '</span><span class="tag ' + v.vehicle_type + '">' + VEH_TYPE[v.vehicle_type] + '</span>' +
        '<span class="vp-info">' + esc(v.brand || '') + '</span></label>').join('') +
    '</div></div>' +
    '<div class="field"><label>保留时长（超时未入场将自动过期并扣 5 分信用分）</label><div class="radio-cards">' +
      [30, 60, 120, 180].map((m) => '<label><input type="radio" name="recHold" value="' + m + '"' + (m === Number(rec.hold_minutes || 60) ? ' checked' : '') + '><span>' + m + ' 分钟</span></label>').join('') +
    '</div></div>';
  openModal({
    title: '预约推荐车位 ' + esc(rec.space_no),
    sub: '智能推荐 · ' + esc(rec.zone_name),
    body,
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn primary">确认预约</button>',
    onOk: async () => {
      const vehicleId = Number($('#modalRoot input[name=recVehicle]:checked')?.value);
      if (!vehicleId) return showNotice('请选择预约车辆', 'warn');
      const hold = Number($('#modalRoot input[name=recHold]:checked')?.value || 60);
      try {
        const data = await api('/api/reservations', { method: 'POST', body: { space_id: rec.space_id, vehicle_id: vehicleId, hold_minutes: hold } });
        closeModal();
        showNotice('预约成功！预约单号 ' + data.res_id + '，已为您保留 ' + hold + ' 分钟');
        refreshCredit();
        await loadRecommendation();
      } catch (e) {
        if (e.status && e.status !== 401) { closeModal(); loadRecommendation().catch(() => {}); }
      }
    },
  });
}

/* ---------------------------- 4.1 车位总览 ---------------------------- */
function floorLabel(level) {
  const n = Number(level);
  const names = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十'];
  const label = names[Math.abs(n)] || Math.abs(n);
  return n === 0 ? '地面层' : n < 0 ? '地下' + label + '层 · B' + Math.abs(n) : '地上' + label + '层 · F' + n;
}
function floorOptions(selected, all = false) {
  const values = state.zones.map(zone => Number(zone.floor_level || 0));
  if (selected !== '' && selected != null) values.push(Number(selected));
  if (!values.length) values.push(0);
  const levels = [...new Set(values)].sort((a,b) => b-a);
  return (all ? '<option value="">全部楼层</option>' : '') + levels.map(n => '<option value="' + n + '"' + (String(selected) === String(n) ? ' selected' : '') + '>' + floorLabel(n) + '</option>').join('');
}
function floorSpaces() {
  return (state.allSpaces || []).filter(sp => (!state.filters.zone_id || String(sp.zone_id) === String(state.filters.zone_id)) && Number(sp.floor_level) === Number(state.selectedFloor));
}
function matchesSpaceFilters(sp) {
  return (!state.filters.type || sp.space_type === state.filters.type) && (!state.filters.status || sp.status === state.filters.status);
}
function syncFloorSelection() {
  const inZone = (state.allSpaces || []).filter(sp => !state.filters.zone_id || String(sp.zone_id) === String(state.filters.zone_id));
  const levels = [...new Set([...inZone.map(sp => Number(sp.floor_level)), ...state.zones.filter(z => !state.filters.zone_id || String(z.zone_id) === String(state.filters.zone_id)).map(z => Number(z.floor_level || 0))])];
  if (!levels.includes(Number(state.selectedFloor))) state.selectedFloor = levels.includes(0) ? 0 : (levels.sort((a,b) => b-a)[0] ?? 0);
  state.spaces = floorSpaces().filter(matchesSpaceFilters);
}
async function loadOwnerSpaces() {
  const [summary, spaces, park, res, zones] = await Promise.all([
    api('/api/summary'), api('/api/spaces'),
    api('/api/parking/my', { silent: true }), api('/api/reservations/my', { silent: true }), api('/api/zones'),
  ]);
  state.serverOffset = parseDT(summary.server_time) - Date.now();
  state.summary = summary;
  state.allSpaces = spaces.list;
  state.zones = zones.list;
  if (state.filters.zone_id && !state.zones.some(z => String(z.zone_id) === String(state.filters.zone_id))) state.filters.zone_id = '';
  state.myParking = park;
  state.myRes = res.list;
  if (state.tab === 'spaces') renderOwnerSpaces();
}

function renderOwnerSpaces() {
  syncFloorSelection();
  const t = state.summary.total;
  const uid = state.user.user_id;
  const f = state.filters;
  const active = state.myParking.active || [];
  const pending = (state.myRes || []).find((r) => r.status === 'pending');

  let banner = '';
  if (active.length) {
    banner = '<div class="card card-pad" style="display:flex;align-items:center;gap:14px;border-left:4px solid var(--brand);background:linear-gradient(90deg,#f2fbf8,#fff)">' +
      '<div style="flex:1"><b>您的车辆 ' + privateText(active[0].plate_no, 'plate_no', '/api/parking/' + active[0].record_id + '/plate') + ' 正在 ' + esc(active[0].space_no) + ' 车位停放</b>' +
      '<span class="muted"> · 已停 ' + durationText(active[0].parked_minutes) + ' · 预估费用 ' + money(active[0].estimated_fee) + '</span></div>' +
      '<button class="btn primary sm" data-act="nav" data-tab="parking">查看并结算 →</button></div>';
  } else if (pending) {
    banner = '<div class="card card-pad" style="display:flex;align-items:center;gap:14px;border-left:4px solid var(--amber);background:linear-gradient(90deg,#fffaf0,#fff)">' +
      '<div style="flex:1"><b>您已预约 ' + esc(pending.space_no) + ' 车位</b>' +
      '<span class="muted"> · 请在保留时间内入场，超时将自动过期并扣除 5 分信用分</span></div>' +
      '<button class="btn primary sm" data-act="enter-reserved" data-space="' + pending.space_id + '" data-vehicle="' + pending.vehicle_id + '" data-res="' + pending.res_id + '">立即入场占用 →</button></div>';
  }

  const stats =
    '<div class="stat-grid">' +
      statCard('总车位', t.total_cnt, '个', '覆盖 ' + state.summary.zones.length + ' 个区域', 'blue', 'grid') +
      statCard('剩余车位', t.free_cnt, '个', '空闲率 ' + t.free_rate + '%', 'green', 'car') +
      statCard('已预约', t.reserved_cnt, '个', '等待车主入场', 'amber', 'calendar') +
      statCard('占用中', t.occupied_cnt, '个', '正在停车计费', 'red', 'clock') +
      statCard('维护中', t.maintenance_cnt, '个', '暂不可使用', 'gray', 'wrench') +
    '</div>';

  const zoneOpts = '<option value="">全部区域</option>' + state.zones.map((z) =>
    '<option value="' + z.zone_id + '"' + (String(f.zone_id) === String(z.zone_id) ? ' selected' : '') + '>' + esc(z.zone_name) + '</option>').join('');
  const typeOpts = '<option value="">全部类型</option>' + Object.entries(SPACE_TYPE).map(([k, v]) =>
    '<option value="' + k + '"' + (f.type === k ? ' selected' : '') + '>' + v + '</option>').join('');
  const statusOpts = '<option value="">全部状态</option>' + Object.entries(SPACE_STATUS).map(([k, v]) =>
    '<option value="' + k + '"' + (f.status === k ? ' selected' : '') + '>' + v + '</option>').join('');

  const content = renderSpaceGrid();

  $('#view').innerHTML = banner + stats +
    '<div class="card">' +
      '<div class="card-head">' +
        '<div><h3>车位分布</h3><div class="sub">' + floorLabel(state.selectedFloor) + ' · 符合条件 ' + state.spaces.length + ' / 本层 ' + floorSpaces().length + ' 个车位 · 每 <span class="mono">30s</span>' + ' 自动刷新</div></div>' +
        '<div class="legend"><span><i class="free"></i>空闲</span><span><i class="reserved"></i>已预约</span><span><i class="occupied"></i>占用中</span><span><i class="maintenance"></i>维护中</span></div>' +
        '<div class="toolbar">' +
          '<select data-filter="zone_id" title="按区域筛选">' + zoneOpts + '</select>' +
          '<select data-filter="type" title="按类型筛选">' + typeOpts + '</select>' +
          '<select data-filter="status" title="按状态筛选">' + statusOpts + '</select>' +
          '<button class="btn sm" data-act="refresh">刷新</button>' +
        '</div>' +
      '</div>' +
      renderFloorNavigation() + content +
    '</div>';

  startTicker();
}

/* ---------------------- 楼层导航与区域车位网格 ---------------------- */
function renderFloorNavigation() {
  const spaces = (state.allSpaces || []).filter(sp => !state.filters.zone_id || String(sp.zone_id) === String(state.filters.zone_id));
  const levels = [...new Set([...spaces.map(sp => Number(sp.floor_level)), ...state.zones.filter(z => !state.filters.zone_id || String(z.zone_id) === String(state.filters.zone_id)).map(z => Number(z.floor_level || 0))])].sort((a,b) => b-a);
  if (!levels.length) levels.push(0);
  return '<div class="floor-navigation" role="group" aria-label="选择停车楼层">' + levels.map(level => {
    const list = spaces.filter(sp => Number(sp.floor_level) === level);
    const free = list.filter(sp => sp.status === 'free').length;
    return '<button type="button" class="floor-tab' + (Number(state.selectedFloor) === level ? ' active' : '') + '" data-act="select-floor" data-floor="' + level + '" aria-pressed="' + (Number(state.selectedFloor) === level) + '"><span class="floor-code">' + (level === 0 ? 'G' : level < 0 ? 'B' + -level : 'F' + level) + '</span><span><b>' + floorLabel(level) + '</b><small>空闲 ' + free + ' / 共 ' + list.length + ' 个</small></span></button>';
  }).join('') + '</div>';
}

function renderSpaceGrid() {
  const onFloor = floorSpaces();
  const pending = (state.myRes || []).find(r => r.status === 'pending');
  const zones = state.zones.filter(zone => (!state.filters.zone_id || String(zone.zone_id) === String(state.filters.zone_id)) &&
    (onFloor.some(sp => Number(sp.zone_id) === Number(zone.zone_id)) ||
      (!(state.allSpaces || []).some(sp => Number(sp.zone_id) === Number(zone.zone_id)) && Number(state.selectedFloor) === Number(zone.floor_level || 0))));
  if (!zones.length) return '<div class="empty">当前楼层暂无车位</div>';
  return '<div class="zone-grids">' + zones.map(zone => {
    const all = onFloor.filter(sp => Number(sp.zone_id) === Number(zone.zone_id));
    const spaces = all.filter(matchesSpaceFilters).sort((a,b) => String(a.space_no).localeCompare(String(b.space_no), 'zh-CN', {numeric:true}) || Number(a.space_id)-Number(b.space_id));
    const free = all.filter(sp => sp.status === 'free').length;
    return '<section class="space-zone" data-space-zone="' + zone.zone_id + '"><div class="space-zone-head"><div><h4>' + esc(zone.zone_name) + '</h4><p>' + esc(zone.location_desc || '暂无位置描述') + '</p></div>' +
      '<span class="muted">本层 ' + all.length + ' 个 · 空闲 ' + free + ' 个' + ((state.filters.type || state.filters.status) ? ' · 符合筛选 ' + spaces.length + ' 个' : '') + '</span></div>' +
      (spaces.length ? '<div class="space-grid">' + spaces.map(sp => spaceTile(sp, state.user.user_id, pending)).join('') + '</div>' :
        '<div class="empty">' + (all.length ? '当前筛选条件下暂无车位' : '本区域尚未添加车位，管理员新增后将自动显示在所属楼层') + '</div>') + '</section>';
  }).join('') + '</div>';
}

function statCard(label, num, unit, hint, tone, icon) {
  return '<div class="card stat tone-' + tone + '">' +
    '<div class="stat-top"><span class="stat-label">' + label + '</span>' +
      '<span class="stat-ico">' + (ICONS[icon] || ICONS.list) + '</span></div>' +
    '<div class="stat-num">' + num + '<small>' + unit + '</small></div>' +
    '<div class="stat-hint">' + hint + '</div></div>';
}

function spaceTile(sp, uid, pendingRes) {
  const mineRes = sp.status === 'reserved' && Number(sp.res_user_id) === Number(uid);
  const minePark = sp.status === 'occupied' && Number(sp.park_user_id) === Number(uid);
  let extra = '', actions = '';
  if (sp.status === 'free') {
    extra = '<span>可预约或直接入场</span>';
    actions = '<button class="btn primary xs" data-act="open-reserve" data-id="' + sp.space_id + '">预约</button>' +
              '<button class="btn xs" data-act="open-occupy" data-id="' + sp.space_id + '">占用</button>';
  } else if (sp.status === 'reserved') {
    if (mineRes) {
      const deadline = pendingRes && Number(pendingRes.space_id) === Number(sp.space_id)
        ? nowTs() + Math.max(0, Number(pendingRes.remain_seconds)) * 1000
        : parseDT(sp.res_expire_time);
      extra = '<span class="mine">我的预约 · 保留至 <b class="mono" data-deadline="' + deadline + '">--:--</b></span>';
      actions = '<button class="btn warn xs" data-act="enter-reserved" data-space="' + sp.space_id + '" data-vehicle="" data-res="' + sp.active_res_id + '">立即入场占用</button>';
    } else {
      extra = '<span>已被 <b>' + esc(sp.res_username || '其他用户') + '</b> 预约</span>';
    }
  } else if (sp.status === 'occupied') {
    if (minePark) {
      extra = '<span class="mine">我的车辆正在停放（' + privateText(sp.park_plate_no, 'plate_no', '/api/parking/' + sp.active_record_id + '/plate') + '）</span>';
      actions = '<button class="btn dark xs" data-act="nav" data-tab="parking">去结算离场</button>';
    } else {
      extra = '<span>车辆 <b>' + esc(maskPlate(sp.park_plate_no || '—')) + '</b> 停放中</span>';
    }
  } else {
    extra = '<span>设备维护中，暂停使用</span>';
  }
  return '<div class="space ' + sp.status + '">' +
    '<div class="sp-top"><div class="sp-no">' + esc(sp.space_no) + '</div>' +
      '<span class="pill ' + sp.status + '">' + SPACE_STATUS[sp.status] + '</span></div>' +
    '<div class="sp-zone" title="' + esc(sp.zone_name) + '">' + esc(sp.zone_name) + ' · ' + floorLabel(sp.floor_level) + '</div>' +
    '<div class="sp-meta"><span class="tag ' + sp.space_type + '">' + SPACE_TYPE[sp.space_type] + '</span>' +
      '<span class="sp-rate"><b>' + money(sp.hourly_rate) + '</b>/时</span></div>' +
    '<div class="sp-extra">' + extra + '</div>' +
    (actions ? '<div class="sp-actions">' + actions + '</div>' : '') +
    '</div>';
}

/* ---- 预约弹窗 ---- */
async function openReserveModal(spaceId) {
  const sp = state.spaces.find((s) => Number(s.space_id) === Number(spaceId));
  if (!sp) return;
  if (!state.vehicles.length) {
    state.vehicles = (await api('/api/vehicles')).list;
  }
  const myPending = (state.myRes || []).find((r) => r.status === 'pending');
  if (myPending) {
    showNotice('您已有待使用的预约（' + myPending.space_no + '），请先取消或完成入场', 'warn');
    return;
  }
  if (!state.vehicles.length) {
    showNotice('请先绑定车辆后再预约', 'warn');
    switchTab('vehicles');
    return;
  }
  // 仅可预约与车位类型匹配的车辆
  const usable = state.vehicles.filter((v) => !(sp.space_type === 'new_energy' && v.vehicle_type !== 'new_energy'));
  if (!usable.length) {
    showNotice('该车位为新能源专用车位，请先绑定新能源车辆', 'warn');
    return;
  }
  const body =
    '<div class="modal-note">车位 <b>' + esc(sp.space_no) + '</b>（' + esc(sp.zone_name) + ' · ' + floorLabel(sp.floor_level) + ' · ' + SPACE_TYPE[sp.space_type] + '）<br>' +
      '费率 <b>' + money(sp.hourly_rate) + '/小时</b>，15 分钟内免费，超出部分按小时向上取整计费。</div>' +
    '<div class="field"><label>选择预约车辆</label><div class="vehicle-pick">' +
      usable.map((v, i) =>
        '<label class="vehicle-opt"><input type="radio" name="vehicle" value="' + v.vehicle_id + '"' + (i === 0 ? ' checked' : '') + '>' +
        '<span class="vp-plate">' + privateText(v.plate_no, 'plate_no', '/api/vehicles/' + v.vehicle_id + '/private') + '</span><span class="tag ' + v.vehicle_type + '">' + VEH_TYPE[v.vehicle_type] + '</span>' +
        '<span class="vp-info">' + esc(v.brand || '') + '</span></label>').join('') +
    '</div></div>' +
    '<div class="field"><label>保留时长（超时未入场将自动过期并扣 5 分信用分）</label>' +
      '<div class="radio-cards">' +
        [30, 60, 120, 180].map((m) => '<label><input type="radio" name="hold" value="' + m + '"' + (m === 60 ? ' checked' : '') + '><span>' + m + ' 分钟</span></label>').join('') +
      '</div></div>';
  openModal({
    title: '预约车位 ' + esc(sp.space_no),
    body,
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn primary">确认预约</button>',
    onOk: async () => {
      const vehicleId = $('#modalRoot input[name=vehicle]:checked')?.value;
      const hold = $('#modalRoot input[name=hold]:checked')?.value || 60;
      try {
        const data = await api('/api/reservations', { method: 'POST', body: { space_id: sp.space_id, vehicle_id: Number(vehicleId), hold_minutes: Number(hold) } });
        closeModal();
        showNotice('预约成功！预约单号 ' + data.res_id + '，已为您保留 ' + hold + ' 分钟');
        refreshSpaces();
        refreshCredit();
      } catch (e) { /* showNotice 已提示 */ }
    },
  });
}

/* ---- 占用（入场）弹窗 ---- */
async function openOccupyModal(spaceId) {
  const sp = state.spaces.find((s) => Number(s.space_id) === Number(spaceId));
  if (!sp) return;
  if (!state.vehicles.length) state.vehicles = (await api('/api/vehicles')).list;
  if (!state.vehicles.length) {
    showNotice('请先绑定车辆后再入场', 'warn');
    switchTab('vehicles');
    return;
  }
  const usable = state.vehicles.filter((v) => !(sp.space_type === 'new_energy' && v.vehicle_type !== 'new_energy'));
  if (!usable.length) {
    showNotice('该车位为新能源专用车位，仅限新能源车辆停放', 'warn');
    return;
  }
  const myPending = (state.myRes || []).find((r) => r.status === 'pending');
  const pendingHint = myPending
    ? '<div class="field"><label>您目前有待使用的预约（' + esc(myPending.space_no) + '），请选择是否前往预约车位入场</label>' +
      '<div class="modal-note">您已预约 <b>' + esc(myPending.space_no) + '</b>。若要占用当前车位，请先在“我的预约”中取消原预约；否则请直接前往 ' + esc(myPending.space_no) + ' 入场。</div></div>'
    : '';
  const body = pendingHint +
    '<div class="modal-note">车位 <b>' + esc(sp.space_no) + '</b>（' + esc(sp.zone_name) + ' · ' + floorLabel(sp.floor_level) + '）· 费率 <b>' + money(sp.hourly_rate) + '/小时</b><br>' +
      '确认入场后开始计费。</div>' +
    (myPending ? '' :
    '<div class="field"><label>选择入场车辆</label><div class="vehicle-pick">' +
      usable.map((v, i) =>
        '<label class="vehicle-opt"><input type="radio" name="vehicle" value="' + v.vehicle_id + '"' + (i === 0 ? ' checked' : '') + '>' +
        '<span class="vp-plate">' + privateText(v.plate_no, 'plate_no', '/api/vehicles/' + v.vehicle_id + '/private') + '</span><span class="tag ' + v.vehicle_type + '">' + VEH_TYPE[v.vehicle_type] + '</span>' +
        '<span class="vp-info">' + esc(v.brand || '') + '</span></label>').join('') +
    '</div></div>');
  openModal({
    title: '占用车位 ' + esc(sp.space_no),
    body,
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          (myPending ? '' : '<button type="submit" class="btn primary">确认入场</button>'),
    onOk: async () => {
      if (myPending) return;
      const vehicleId = $('#modalRoot input[name=vehicle]:checked')?.value;
      try {
        const data = await api('/api/parking/occupy', { method: 'POST', body: { space_id: sp.space_id, vehicle_id: Number(vehicleId) } });
        closeModal();
        showNotice(data.msg || '入场成功');
        refreshSpaces();
      } catch (e) { /* showNotice 已提示 */ }
    },
  });
}

async function refreshSpaces() {
  try { await loadOwnerSpaces(); if (state.tab === 'map') await loadMap(); } catch (e) { console.warn(e); }
}

async function refreshCredit() {
  try {
    const d = await api('/api/me', { silent: true });
    state.user = d.user;
    const pill = $('#creditPill');
    if (Number(state.user.credit_score) !== undefined) {
      pill.textContent = '信用分 ' + state.user.credit_score;
      pill.classList.toggle('low', Number(state.user.credit_score) < 80);
    }
  } catch (e) { /* ignore */ }
}

/* ---------------------------- 4.2 我的预约 ---------------------------- */
async function loadMyReservations() {
  const [res, me] = await Promise.all([api('/api/reservations/my'), api('/api/me', { silent: true })]);
  state.serverOffset = parseDT(res.server_time) - Date.now();
  state.myRes = res.list;
  state.user = me.user;
  renderMyReservations();
}

function renderMyReservations() {
  const list = state.myRes || [];
  const pendingCnt = list.filter((r) => r.status === 'pending').length;
  const rows = list.map((r) => {
    let remainHtml = '—', ops = '';
    if (r.status === 'pending') {
      const deadline = nowTs() + Math.max(0, Number(r.remain_seconds)) * 1000;
      remainHtml = '<b class="mono" data-deadline="' + deadline + '">--:--</b>';
      ops = '<button class="btn warn xs" data-act="enter-reserved" data-space="' + r.space_id + '" data-vehicle="' + r.vehicle_id + '" data-res="' + r.res_id + '">立即入场占用</button>' +
            '<button class="btn danger xs" data-act="cancel-res" data-id="' + r.res_id + '" data-space="' + esc(r.space_no) + '">取消预约</button>';
    }
    return '<tr>' +
      '<td class="strong">#' + r.res_id + '</td>' +
      '<td><span class="mono strong">' + esc(r.space_no) + '</span><div class="muted" style="font-size:12px">' + esc(r.zone_name) + '</div></td>' +
      '<td><span class="plate">' + privateText(r.plate_no, 'plate_no', '/api/reservations/' + r.res_id + '/plate') + '</span><div class="muted" style="font-size:12px">' + esc(r.brand || '') + '</div></td>' +
      '<td>' + fmtDTShort(r.start_time) + '</td>' +
      '<td>' + fmtDTShort(r.expire_time) + '</td>' +
      '<td>' + remainHtml + '</td>' +
      '<td><span class="pill ' + r.status + '">' + RES_STATUS[r.status] + '</span></td>' +
      '<td><div class="actions">' + (ops || '<span class="muted">—</span>') + '</div></td></tr>';
  }).join('');

  $('#view').innerHTML =
    (pendingCnt
      ? '<div class="card card-pad" style="display:flex;align-items:center;gap:12px;border-left:4px solid var(--amber);background:linear-gradient(90deg,#fffaf0,#fff)">' +
        '<div style="flex:1"><b>您有 ' + pendingCnt + ' 个待使用的预约</b><span class="muted"> · 请在保留时间内前往对应车位并点击“立即入场占用”；超时将过期并扣 5 分信用分</span></div></div>'
      : '') +
    '<div class="card">' +
      '<div class="card-head"><div><h3>预约记录</h3><div class="sub">共 ' + list.length + ' 条</div></div>' +
        '<button class="btn sm" data-act="refresh">刷新</button></div>' +
      (list.length
        ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>预约单号</th><th>车位</th><th>车辆</th><th>开始时间</th><th>保留截止</th><th>剩余时间</th><th>状态</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="empty"><span class="big">📅</span>还没有预约记录，去“车位总览”预约一个车位吧</div>') +
    '</div>';
  startTicker();
}

function cancelReservation(resId, spaceNo) {
  confirmModal({
    title: '取消预约 #' + resId,
    html: '确定取消车位 <b>' + esc(spaceNo || '') + '</b> 的预约吗？取消后释放车位，不扣信用分。',
    okText: '确认取消预约',
    okClass: 'danger',
    onOk: async () => {
      try {
        await api('/api/reservations/' + resId + '/cancel', { method: 'POST' });
        closeModal();
        showNotice('预约已取消，车位已释放');
        if (state.tab === 'recommend') loadRecommendation().catch(() => {});
        else reloadTab();
      } catch (e) { /* ignore */ }
    },
  });
}

function enterReserved(spaceId, vehicleId, resId) {
  openModal({
    title: '凭预约入场占用',
    sub: '核销预约单 #' + (resId || '—') + '',
    body: '<div class="modal-note">系统将校验您的有效预约：必须前往预约的车位、使用预约时绑定的车辆入场。<br>入场后车位状态变为 <b>占用中</b>，预约单变为 <b>已核销</b>，并开始计费（15 分钟内免费）。</div>',
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn primary">确认入场</button>',
    onOk: async () => {
      try {
        const data = await api('/api/parking/occupy', { method: 'POST', body: { space_id: Number(spaceId), vehicle_id: Number(vehicleId) } });
        closeModal();
        showNotice(data.msg || '入场成功');
        if (state.tab === 'reservations') switchTab('parking');
        else if (state.tab === 'recommend') loadRecommendation().catch(() => {});
        else reloadTab();
      } catch (e) { /* ignore */ }
    },
  });
}

/* ---------------------------- 4.3 我的停车 ---------------------------- */
async function loadMyParking() {
  const d = await api('/api/parking/my');
  state.serverOffset = parseDT(d.server_time) - Date.now();
  state.myParking = d;
  renderMyParking();
}

function renderMyParking() {
  const active = state.myParking.active || [];
  const history = state.myParking.history || [];

  const heroes = active.map((a) =>
    '<div class="card parking-hero">' +
      '<div><div class="ph-space">' + esc(a.space_no) + '</div><div class="ph-zone">' + esc(a.zone_name) + ' · ' + SPACE_TYPE[a.space_type] + ' · ' + money(a.hourly_rate) + '/小时</div>' +
        '<div style="margin-top:10px;font-size:13px;color:#c6d9e6">车牌 <b class="mono" style="color:#fff">' + privateText(a.plate_no, 'plate_no', '/api/parking/' + a.record_id + '/plate') + '</b> · 入场时间 <b style="color:#fff">' + esc(a.entry_time) + '</b></div></div>' +
      '<div class="ph-kv">' +
        '<div><span>已停车时长</span><b class="ph-dur" data-since="' + parseDT(a.entry_time) + '">--:--:--</b></div>' +
        '<div><span>计费规则</span><b>15 分钟免费，之后按小时向上取整</b></div>' +
        '<div><span>计费时长</span><b data-billed="1" data-since="' + parseDT(a.entry_time) + '">—</b></div>' +
      '</div>' +
      '<div style="text-align:right"><div style="font-size:12px;color:#a9c4d4;margin-bottom:4px">预估费用（实时）</div>' +
        '<div class="ph-fee"><small>¥</small><span data-fee="1" data-since="' + parseDT(a.entry_time) + '" data-rate="' + a.hourly_rate + '">0.00</span></div>' +
        '<button class="btn" style="margin-top:12px" data-act="exit-park" data-id="' + a.record_id + '" data-plate="' + esc(maskPlate(a.plate_no)) + '">离场结算</button></div>' +
    '</div>').join('');

  const rows = history.map((h) =>
    '<tr><td class="strong">#' + h.record_id + '</td>' +
      '<td><span class="mono strong">' + esc(h.space_no) + '</span><div class="muted" style="font-size:12px">' + esc(h.zone_name) + '</div></td>' +
      '<td class="plate">' + privateText(h.plate_no, 'plate_no', '/api/parking/' + h.record_id + '/plate') + '</td>' +
      '<td>' + fmtDTShort(h.entry_time) + '</td>' +
      '<td>' + (h.exit_time ? fmtDTShort(h.exit_time) : '—') + '</td>' +
      '<td>' + (h.duration_minutes != null ? durationText(h.duration_minutes) : '—') + '</td>' +
      '<td class="num strong">' + money(h.fee) + '</td>' +
      '<td><span class="pill ' + h.status + '">' + REC_STATUS[h.status] + '</span> ' + (h.status === 'finished' ? '<span class="pill ' + h.pay_status + '">' + PAY_STATUS[h.pay_status] + '</span>' : '') + '</td>' +
      '<td class="muted">' + (h.res_id ? '预约 #' + h.res_id : '临时停车') + '</td></tr>').join('');

  $('#view').innerHTML =
    (heroes || '<div class="card"><div class="empty"><span class="big">🚗</span>当前没有正在停放的车辆，可在“车位总览”选择空闲车位直接占用入场</div></div>') +
    '<div class="card"><div class="card-head"><div><h3>历史停车记录</h3></div>' +
      '<button class="btn sm" data-act="refresh">刷新</button></div>' +
      (history.length
        ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>记录号</th><th>车位</th><th>车牌</th><th>入场</th><th>离场</th><th>时长</th><th class="num">费用</th><th>状态</th><th>类型</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="empty">暂无历史记录</div>') +
    '</div>';
  startTicker();
}

function exitParking(recordId, plate) {
  const a = (state.myParking.active || []).find((x) => Number(x.record_id) === Number(recordId));
  let est = 0, mins = 0;
  if (a) {
    mins = Math.max(0, Math.floor((nowTs() - parseDT(a.entry_time)) / 60000));
    est = feeCalc(a.hourly_rate, mins);
  }
  openModal({
    title: '离场结算确认',
    body: '<div class="modal-note">车辆 <b>' + esc(plate || '') + '</b>' + (a ? '，车位 <b>' + esc(a.space_no) + '</b>' : '') + '<br>离场后车位将立即释放为空闲，15 分钟内免费。</div>' +
      '<div class="fee-preview"><span class="lbl">当前预估（' + durationText(mins) + '）</span><span class="val">' + money(est) + '</span></div>',
    foot: '<button type="button" class="btn" data-act="close-modal">再等等</button>' +
          '<button type="submit" class="btn primary">确认离场并支付</button>',
    onOk: async () => {
      try {
        const data = await api('/api/parking/' + recordId + '/exit', { method: 'POST' });
        closeModal();
        showNotice(data.msg || '离场结算成功');
        reloadTab();
      } catch (e) { /* ignore */ }
    },
  });
}

/* ---------------------------- 4.4 我的车辆 ---------------------------- */
async function loadVehicles() {
  const d = await api('/api/vehicles');
  state.vehicles = d.list;
  renderVehicles();
}

function renderVehicles() {
  const cards = state.vehicles.map((v) =>
    '<div class="vehicle">' +
      '<div style="display:flex;align-items:center;gap:8px">' +
        '<div class="v-plate' + (v.vehicle_type === 'new_energy' ? ' new-energy' : '') + '">' + privateText(v.plate_no, 'plate_no', '/api/vehicles/' + v.vehicle_id + '/private') + '</div></div>' +
      '<div class="v-brand">' + esc(v.brand || '未填写品牌') + (v.color ? ' · ' + esc(v.color) : '') + '</div>' +
      '<div class="v-meta"><span class="tag ' + v.vehicle_type + '">' + VEH_TYPE[v.vehicle_type] + '</span> · 绑定于 ' + fmtDTShort(v.created_at) + '</div>' +
      '<div class="v-actions"><button class="btn xs" data-act="edit-vehicle" data-id="' + v.vehicle_id + '">编辑</button>' +
        '<button class="btn danger xs" data-act="del-vehicle" data-id="' + v.vehicle_id + '" data-plate="' + esc(maskPlate(v.plate_no)) + '">删除</button></div>' +
    '</div>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>我的车辆（' + state.vehicles.length + ' / 5）</h3>' +
      '</div>' +
      '<button class="btn primary sm" data-act="add-vehicle">＋ 绑定车辆</button></div>' +
      '<div class="vehicle-grid">' + cards +
        '<div class="vehicle add" data-act="add-vehicle" role="button">＋ 添加新车辆</div>' +
      '</div></div>';
}

function vehicleModal(vehicle) {
  const v = vehicle || { plate_no: '', vehicle_type: 'normal', brand: '', color: '' };
  const isEdit = !!vehicle;
  const body =
    '<div class="field"><label>车牌号</label>' + (isEdit ? privateInput('vfPlate', v.plate_no, 'plate_no', '/api/vehicles/' + v.vehicle_id + '/private', true) : '<input type="text" id="vfPlate" placeholder="如 鄂A12345 或 鄂AD12345（新能源）" required>') + '</div>' +
    '<div class="field"><label>车辆类型</label><select id="vfType">' +
      Object.entries(VEH_TYPE).map(([k, t]) => '<option value="' + k + '"' + (v.vehicle_type === k ? ' selected' : '') + '>' + t + '</option>').join('') +
    '</select></div>' +
    '<div class="field-row"><div class="field"><label>品牌型号</label><input type="text" id="vfBrand" placeholder="如 比亚迪汉" value="' + esc(v.brand) + '"></div>' +
    '<div class="field"><label>颜色</label><input type="text" id="vfColor" placeholder="如 黑色" value="' + esc(v.color) + '"></div></div>' +
    '<p class="form-hint">新能源专用车位仅限新能源车辆。</p>';
  openModal({
    title: isEdit ? '编辑车辆' : '绑定新车辆',
    body,
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn primary">' + (isEdit ? '保存修改' : '确认绑定') + '</button>',
    onOk: async () => {
      let plate = privateInputValue($('#vfPlate'));
      // 未改动脱敏占位值时，沿用服务端明文，避免把星号写回数据库
      if (isEdit && plate === maskPlate(v.plate_no)) {
        try { plate = (await api('/api/vehicles/' + v.vehicle_id + '/private')).plate_no; } catch (e) { /* ignore */ }
      }
      const payload = {
        plate_no: plate,
        vehicle_type: $('#vfType').value,
        brand: $('#vfBrand').value.trim(),
        color: $('#vfColor').value.trim(),
      };
      try {
        if (isEdit) await api('/api/vehicles/' + v.vehicle_id, { method: 'PUT', body: payload });
        else await api('/api/vehicles', { method: 'POST', body: payload });
        closeModal();
        showNotice(isEdit ? '车辆信息已更新' : '车辆绑定成功');
        loadVehicles();
      } catch (e) { /* ignore */ }
    },
  });
}

/* ============================ 5. 管理端页面 ============================ */

/* ---------------------------- 5.1 数据概览 ---------------------------- */
async function loadDashboard() {
  const [ov, rev, spend] = await Promise.all([
    api('/api/admin/overview'),
    api('/api/admin/stats/revenue?days=7'),
    api('/api/admin/stats/spending?limit=8'),
  ]);
  state.serverOffset = parseDT(ov.server_time) - Date.now();
  state.admin.overview = ov;
  state.admin.revenue = rev.list || [];
  state.admin.spending = spend.list || [];
  renderDashboard();
}

function lastNDays(n) {
  const arr = [];
  const now = new Date(nowTs());
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    arr.push(d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()));
  }
  return arr;
}

function renderDashboard() {
  const ov = state.admin.overview;
  const t = ov.total;
  const days = lastNDays(7);
  const revMap = {};
  (state.admin.revenue || []).forEach((r) => { revMap[String(r.stat_date).slice(0, 10)] = r; });
  const bars = days.map((d) => {
    const r = revMap[d] || { total_fee: 0, order_cnt: 0 };
    return { date: d, fee: Number(r.total_fee || 0), cnt: r.order_cnt || 0 };
  });
  const maxFee = Math.max(1, ...bars.map((b) => b.fee));

  const zoneRows = ov.zones.map((z) => {
    const used = Number(z.total_cnt) - Number(z.free_cnt);
    const usedRate = Number(z.total_cnt) ? Math.round(used / Number(z.total_cnt) * 100) : 0;
    const tone = usedRate >= 80 ? 'red' : usedRate >= 50 ? 'amber' : '';
    return '<tr><td class="strong" style="min-width:96px">' + esc(z.zone_name) + '<div class="muted" style="font-size:12px;font-weight:400">' + esc(z.location_desc) + '</div></td>' +
      '<td class="num">' + z.total_cnt + '</td><td class="num" style="color:var(--brand);font-weight:700">' + z.free_cnt + '</td>' +
      '<td class="num">' + z.reserved_cnt + '</td><td class="num">' + z.occupied_cnt + '</td><td class="num">' + z.maintenance_cnt + '</td>' +
      '<td style="min-width:118px;width:118px"><div class="progress ' + tone + '"><i style="width:' + usedRate + '%"></i></div>' +
        '<div class="muted" style="font-size:11px;margin-top:4px;line-height:1.45">使用率 ' + usedRate + '%<br>空闲率 ' + z.free_rate + '%</div></td></tr>';
  }).join('');

  const activeRows = (ov.active_parking || []).map((a) =>
    '<tr><td class="plate">' + privateText(a.plate_no, 'plate_no', '/api/admin/records/' + a.record_id + '/plate') + '</td><td class="strong">' + esc(a.real_name) + ' <span class="muted">(' + esc(a.username) + ')</span></td>' +
      '<td><span class="mono strong">' + esc(a.space_no) + '</span> <span class="muted">' + esc(a.zone_name) + '</span></td>' +
      '<td>' + fmtDTShort(a.entry_time) + '</td><td>' + durationText(a.parked_minutes) + '</td><td class="num strong">' + money(a.estimated_fee) + '</td>' +
      '<td>' + (a.res_id ? '预约 #' + a.res_id : '<span class="muted">临时停车</span>') + '</td></tr>').join('');

  const spendRows = (state.admin.spending || []).map((u, i) =>
    '<tr><td class="strong">' + (i + 1) + '</td><td>' + esc(u.real_name) + ' <span class="muted">(' + esc(u.username) + ')</span></td>' +
      '<td class="num">' + u.order_cnt + '</td><td class="num">' + durationText(u.total_minutes) + '</td><td class="num strong">' + money(u.total_fee) + '</td>' +
      '<td class="num">' + u.credit_score + '</td></tr>').join('');

  $('#view').innerHTML =
    '<div class="stat-grid">' +
      statCard('总车位', t.total_cnt, '个', '空闲 ' + t.free_cnt + ' · 空闲率 ' + t.free_rate + '%', 'blue', 'grid') +
      statCard('占用中', t.occupied_cnt, '个', '正在计费车辆 ' + ov.active_parking.length + ' 辆', 'red', 'car') +
      statCard('已预约待入场', ov.pending_reservations, '单', '已预约车位 ' + t.reserved_cnt + ' 个', 'amber', 'calendar') +
      statCard('今日订单', ov.today.order_cnt, '单', '今日营收 ' + money(ov.today.fee), 'violet', 'list') +
      statCard('累计营收', money(ov.revenue.total_fee).replace('¥', ''), '元', '累计完成 ' + ov.revenue.order_cnt + ' 单', 'green', 'chart') +
    '</div>' +
    '<div class="card"><div class="card-head"><div><h3>近 7 天营收趋势</h3></div>' +
      '<span class="pill ok">合计 ' + money(bars.reduce((a, b) => a + b.fee, 0)) + '</span></div>' +
      '<div class="chart">' + bars.map((b) =>
        '<div class="bar-col" title="' + b.date + ' · ' + b.cnt + ' 单 · ' + money(b.fee) + '">' +
          '<div class="bar-val">' + (b.fee > 0 ? '¥' + b.fee : '') + '</div>' +
          '<div class="bar' + (b.fee > 0 ? '' : ' zero') + '" style="height:' + (b.fee > 0 ? Math.max(6, Math.round(b.fee / maxFee * 130)) : 4) + 'px"></div>' +
          '<div class="bar-label">' + b.date.slice(5) + '</div></div>').join('') +
      '</div></div>' +
    '<div class="obj-grid">' +
      '<div class="card"><div class="card-head"><div><h3>各区域车位使用情况</h3></div></div>' +
        '<div class="table-wrap"><table class="tbl"><thead><tr><th>区域</th><th class="num">总数</th><th class="num">空闲</th><th class="num">已预约</th><th class="num">占用</th><th class="num">维护</th><th>使用率</th></tr></thead><tbody>' + zoneRows + '</tbody></table></div></div>' +
      '<div class="card"><div class="card-head"><div><h3>用户消费排行</h3></div></div>' +
        (spendRows ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>#</th><th>用户</th><th class="num">订单</th><th class="num">总时长</th><th class="num">消费</th><th class="num">信用分</th></tr></thead><tbody>' + spendRows + '</tbody></table></div>' : '<div class="empty">暂无已完成订单</div>') + '</div>' +
    '</div>' +
    '<div class="card"><div class="card-head"><div><h3>实时在停车辆</h3></div>' +
      '<span class="pill ' + (ov.active_parking.length ? 'occupied' : 'free') + '">' + ov.active_parking.length + ' 辆在停</span></div>' +
      (activeRows ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>车牌</th><th>车主</th><th>车位</th><th>入场时间</th><th>已停时长</th><th class="num">预估费用</th><th>类型</th></tr></thead><tbody>' + activeRows + '</tbody></table></div>' : '<div class="empty">当前没有正在停放的车辆</div>') +
    '</div>';
  startTicker();
}

/* ---------------------------- 5.2 车位管理 ---------------------------- */
async function loadAdminSpaces() {
  state.zones = (await api('/api/zones')).list;
  const f = state.filters;
  const q = new URLSearchParams();
  if (f.zone_id) q.set('zone_id', f.zone_id);
  if (f.type) q.set('type', f.type);
  if (f.status) q.set('status', f.status);
  if (f.keyword) q.set('keyword', f.keyword);
  if (f.floor_level !== '' && f.floor_level != null) q.set('floor_level', f.floor_level);
  const d = await api('/api/spaces?' + q.toString());
  state.admin.spaces = d.list;
  renderAdminSpaces();
}

function renderAdminSpaces() {
  if (state.tab !== 'admin-spaces' || state.user?.role !== 'admin') return;
  const f = state.filters;
  const list = state.admin.spaces || [];
  const rows = list.map((s) => {
    const locked = s.status === 'reserved' || s.status === 'occupied';
    const ownerTxt = s.status === 'reserved' ? '预约人：' + esc(s.res_username || '—') : s.status === 'occupied' ? '车主：' + esc(s.park_username || '—') + ' / ' + privateText(s.park_plate_no, 'plate_no', '/api/admin/records/' + s.active_record_id + '/plate') : '';
    return '<tr>' +
      '<td><span class="mono strong">' + esc(s.space_no) + '</span></td>' +
      '<td>' + esc(s.zone_name) + '<div class="muted">' + floorLabel(s.floor_level) + '</div></td>' +
      '<td><span class="tag ' + s.space_type + '">' + SPACE_TYPE[s.space_type] + '</span></td>' +
      '<td class="num">' + money(s.hourly_rate) + '</td>' +
      '<td><span class="pill ' + s.status + '">' + SPACE_STATUS[s.status] + '</span><div class="muted" style="font-size:11.5px">' + ownerTxt + '</div></td>' +
      '<td class="mono muted">v' + s.version + '</td>' +
      '<td><div class="actions">' +
        '<button class="btn xs" data-act="edit-space" data-id="' + s.space_id + '" ' + (locked ? 'disabled title="车位被预约或占用时不能修改"' : '') + '>编辑</button>' +
        (s.status === 'free' ? '<button class="btn warn xs" data-act="toggle-maint" data-id="' + s.space_id + '">设为维护</button>' : '') +
        (s.status === 'maintenance' ? '<button class="btn xs" data-act="toggle-maint" data-id="' + s.space_id + '">恢复空闲</button>' : '') +
        '<button class="btn danger xs" data-act="del-space" data-id="' + s.space_id + '" data-no="' + esc(s.space_no) + '" ' + (locked ? 'disabled' : '') + '>删除</button>' +
      '</div></td></tr>';
  }).join('');

  $('#view').innerHTML =
    '<div class="card"><div class="card-head">' +
      '<div><h3>车位列表（' + list.length + ' 个）</h3></div>' +
      '<div class="toolbar">' +
        '<select data-filter="zone_id"><option value="">全部区域</option>' + state.zones.map((z) => '<option value="' + z.zone_id + '"' + (String(f.zone_id) === String(z.zone_id) ? ' selected' : '') + '>' + esc(z.zone_name) + '</option>').join('') + '</select>' +
        '<select data-filter="status"><option value="">全部状态</option>' + Object.entries(SPACE_STATUS).map(([k, v]) => '<option value="' + k + '"' + (f.status === k ? ' selected' : '') + '>' + v + '</option>').join('') + '</select>' +
        '<select data-filter="floor_level" title="按楼层筛选">' + floorOptions(f.floor_level ?? '', true) + '</select>' +
        '<input type="text" data-filter-input="keyword" placeholder="搜索车位编号…" value="' + esc(f.keyword || '') + '">' +
        '<button class="btn sm" data-act="search-spaces">搜索</button>' +
        '<button class="btn primary sm" data-act="add-space">＋ 新增车位</button>' +
      '</div></div>' +
      (list.length
        ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>编号</th><th>区域</th><th>类型</th><th class="num">费率</th><th>状态</th><th>版本</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="empty">没有符合条件的车位</div>') +
    '</div>';
}

function spaceFormModal(space) {
  const s = space || { zone_id: state.zones[0]?.zone_id, space_no: '', space_type: 'normal', hourly_rate: 5, status: 'free', version: 0 };
  const isEdit = !!space;
  const originalPrefix = state.zones.find(z => Number(z.zone_id) === Number(s.zone_id))?.zone_code || '';
  const initialSequence = isEdit ? String(s.space_no).slice(originalPrefix.length) : '';
  const body =
    '<div class="field-row"><div class="field"><label>所属区域</label><select id="sfZone">' +
      state.zones.map((z) => '<option value="' + z.zone_id + '"' + (Number(s.zone_id) === Number(z.zone_id) ? ' selected' : '') + '>' + esc(z.zone_name) + '（' + esc(z.zone_code || '') + '）</option>').join('') + '</select></div>' +
    '<div class="field"><label>数字序号</label><input type="text" inputmode="numeric" pattern="[0-9]+" id="sfNo" placeholder="如 2 或 02" maxlength="9" value="' + esc(initialSequence) + '" required></div></div>' +
    '<div class="field-row"><div class="field"><label>车位类型</label><select id="sfType">' +
      Object.entries(SPACE_TYPE).map(([k, v]) => '<option value="' + k + '"' + (s.space_type === k ? ' selected' : '') + '>' + v + '</option>').join('') + '</select></div>' +
    '<div class="field"><label>费率（元/小时）</label><input type="number" id="sfRate" step="0.5" min="0" max="9999" value="' + esc(s.hourly_rate) + '" required></div></div>' +
    (isEdit
      ? '<div class="field"><label>状态</label><select id="sfStatus"><option value="free"' + (s.status === 'free' ? ' selected' : '') + '>空闲</option><option value="maintenance"' + (s.status === 'maintenance' ? ' selected' : '') + '>维护中</option></select></div>'
      : '');
  state.editing.space = space || null;
  openModal({
    title: isEdit ? '编辑车位 ' + esc(s.space_no) : '新增车位',
    body,
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button>' +
          '<button type="submit" class="btn primary">' + (isEdit ? '保存修改' : '确认新增') + '</button>',
    onOk: async () => {
      const payload = {
        zone_id: Number($('#sfZone').value),
        space_sequence: $('#sfNo').value.trim(),
        space_type: $('#sfType').value,
        hourly_rate: Number($('#sfRate').value),
      };
      try {
        if (isEdit) {
          payload.status = $('#sfStatus').value;
          payload.version = Number(space.version);
          await api('/api/admin/spaces/' + space.space_id, { method: 'PUT', body: payload });
          showNotice('车位信息已更新');
        } else {
          await api('/api/admin/spaces', { method: 'POST', body: payload });
          showNotice('车位已新增');
        }
        closeModal();
        loadAdminSpaces();
      } catch (e) {
        if (e.status === 409) { closeModal(); loadAdminSpaces(); }
      }
    },
  });
  const updatePreview = () => {
    const zone = state.zones.find(z => Number(z.zone_id) === Number($('#sfZone').value));
    $('#sfNo').placeholder = String(zone?.next_sequence || 1);
  };
  $('#sfZone').addEventListener('change', updatePreview);
  $('#sfNo').addEventListener('input', updatePreview);
  updatePreview();

}

function toggleMaintenance(spaceId) {
  const s = (state.admin.spaces || []).find((x) => Number(x.space_id) === Number(spaceId));
  if (!s) return;
  const target = s.status === 'free' ? 'maintenance' : 'free';
  confirmModal({
    title: target === 'maintenance' ? '设为维护中' : '恢复为空闲',
    html: '确定将车位 <b>' + esc(s.space_no) + '</b> ' + (target === 'maintenance' ? '设为维护状态（用户将无法预约/占用）' : '恢复为空闲状态') + '吗？',
    okText: '确认',
    okClass: target === 'maintenance' ? 'warn' : 'primary',
    onOk: async () => {
      try {
        await api('/api/admin/spaces/' + s.space_id, {
          method: 'PUT',
          body: { zone_id: s.zone_id, space_no: s.space_no, space_type: s.space_type, hourly_rate: s.hourly_rate, status: target, version: s.version },
        });
        closeModal();
        showNotice('操作成功');
        loadAdminSpaces();
      } catch (e) { if (e.status === 409) { closeModal(); loadAdminSpaces(); } }
    },
  });
}

/* ---------------------------- 5.3 区域管理 ---------------------------- */
async function loadAdminZones() {
  const d = await api('/api/summary');
  state.admin.zones = d.zones;
  state.zones = (await api('/api/zones')).list;
  renderAdminZones();
}

function renderAdminZones() {
  const list = state.admin.zones || [];
  const rows = list.map((z) =>
    '<tr><td class="strong">' + esc(z.zone_name) + '<div class="muted" style="font-size:12px;margin-top:4px">' +
      (floorLabel(state.zones.find(zone => Number(zone.zone_id) === Number(z.zone_id))?.floor_level || 0) + ' · ' + z.total_cnt + ' 个车位') + '</div></td><td class="muted">' + esc(z.location_desc || '—') + '</td>' +
      '<td class="num">' + z.total_cnt + '</td><td class="num" style="color:var(--brand);font-weight:700">' + z.free_cnt + '</td>' +
      '<td class="num">' + z.reserved_cnt + '</td><td class="num">' + z.occupied_cnt + '</td><td class="num">' + z.maintenance_cnt + '</td>' +
      '<td><div class="actions"><button class="btn xs" data-act="edit-zone" data-id="' + z.zone_id + '">编辑</button>' +
        '<button class="btn danger xs" data-act="del-zone" data-id="' + z.zone_id + '" data-name="' + esc(z.zone_name) + '">删除</button></div></td></tr>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>停车区域（' + list.length + ' 个）</h3><div class="sub">区域下仍有车位时不允许删除（外键 RESTRICT 约束 + 存储过程校验）</div></div>' +
      '<button class="btn primary sm" data-act="add-zone">＋ 新增区域</button></div>' +
      '<div class="table-wrap"><table class="tbl"><thead><tr><th>区域名称</th><th>位置描述</th><th class="num">总车位</th><th class="num">空闲</th><th class="num">已预约</th><th class="num">占用</th><th class="num">维护</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div>';
}

function zoneModal(zone) {
  const z = zone ? (state.zones.find((x) => Number(x.zone_id) === Number(zone)) || {}) : { zone_name: '', location_desc: '', floor_level: 0 };
  const isEdit = !!zone;
  openModal({
    title: isEdit ? '编辑区域' : '新增区域',
    body: '<div class="field"><label>区域名称</label><input type="text" id="zfName" maxlength="30" value="' + esc(z.zone_name) + '" required placeholder="如 E区·北门停车场"></div>' +
      '<div class="field"><label>所属楼层</label><input type="number" id="zfFloor" min="-20" max="100" step="1" value="' + Number(z.floor_level || 0) + '" required><p class="form-hint">0 为地面，-1 为地下一层，1 为地上一层。</p></div>' +
      '<div class="field"><label>位置描述</label><input type="text" id="zfDesc" maxlength="100" value="' + esc(z.location_desc || '') + '" placeholder="如 北门西侧"><p class="form-hint">地图落点请保存后在「校区地图」中设置（支持地图点选或输入经纬度）。</p></div>',
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button><button type="submit" class="btn primary">' + (isEdit ? '保存' : '新增') + '</button>',
    onOk: async () => {
      const payload = { zone_name: $('#zfName').value.trim(), location_desc: $('#zfDesc').value.trim(), floor_level: Number($('#zfFloor').value) };
      try {
        if (isEdit) await api('/api/admin/zones/' + z.zone_id, { method: 'PUT', body: payload });
        else await api('/api/admin/zones', { method: 'POST', body: payload });
        closeModal();
        showNotice(isEdit ? '区域已更新' : '区域已新增');
        state.zones = [];
        loadAdminZones();
      } catch (e) { /* ignore */ }
    },
  });
}

/* ---------------------------- 5.4 用户管理 ---------------------------- */
async function loadAdminUsers() {
  state.admin.users = (await api('/api/admin/users')).list;
  renderAdminUsers();
}

function renderAdminUsers() {
  const list = state.admin.users || [];
  const rows = list.map((u) =>
    '<tr><td class="strong">#' + u.user_id + '</td>' +
      '<td class="mono strong">' + esc(u.username) + '</td>' +
      '<td>' + esc(u.real_name) + '</td>' +
      '<td class="mono">' + privateText(u.phone, 'phone', '/api/admin/users/' + u.user_id + '/private') + '</td>' +
      '<td><span class="pill ' + u.role + '">' + (u.role === 'admin' ? '管理员' : '车主') + '</span></td>' +
      '<td class="num">' + u.credit_score + '</td>' +
      '<td>' + (Number(u.status) === 1 ? '<span class="pill ok">正常</span>' : '<span class="pill disabled">已禁用</span>') + '</td>' +
      '<td class="num">' + u.vehicle_cnt + ' / ' + u.res_cnt + ' / ' + u.rec_cnt + '</td>' +
      '<td>' + fmtDTShort(u.created_at) + '</td>' +
      '<td><div class="actions"><button class="btn xs" data-act="edit-user" data-id="' + u.user_id + '">编辑</button>' +
        '<button class="btn warn xs" data-act="reset-pwd" data-id="' + u.user_id + '" data-name="' + esc(u.username) + '">重置密码</button></div></td></tr>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>系统用户（' + list.length + ' 人）</h3><div class="sub">车 / 预约 / 记录 数量 · 角色与启停即时生效（每次请求从数据库读取最新状态）</div></div>' +
      '<button class="btn sm" data-act="refresh">刷新</button></div>' +
      '<div class="table-wrap"><table class="tbl"><thead><tr><th>ID</th><th>用户名</th><th>姓名</th><th>手机号</th><th>角色</th><th class="num">信用分</th><th>状态</th><th class="num">车辆/预约/记录</th><th>注册时间</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div></div>';
}

function userModal(userId) {
  const u = (state.admin.users || []).find((x) => Number(x.user_id) === Number(userId));
  if (!u) return;
  openModal({
    title: '编辑用户 · ' + esc(u.username),
    sub: esc(u.real_name) + ' · ' + esc(maskPhone(u.phone)),
    body: '<div class="field"><label>绑定手机号（脱敏展示）</label><div style="display:flex;gap:8px;align-items:center">' +
        privateInput('ufPhone', u.phone, 'phone', '/api/admin/users/' + u.user_id + '/private') + '</div></div>' +
      '<div class="field"><label>角色</label><select id="ufRole"><option value="owner"' + (u.role === 'owner' ? ' selected' : '') + '>车主</option><option value="admin"' + (u.role === 'admin' ? ' selected' : '') + '>管理员</option></select></div>' +
      '<div class="field"><label>账号状态</label><select id="ufStatus"><option value="1"' + (Number(u.status) === 1 ? ' selected' : '') + '>正常</option><option value="0"' + (Number(u.status) === 0 ? ' selected' : '') + '>禁用（无法登录与预约）</option></select></div>' +
      '<div class="field"><label>信用分（0~150）</label><input type="number" id="ufCredit" min="0" max="150" value="' + u.credit_score + '"><p class="form-hint">预约超时未入场由触发器自动扣 5 分，管理员可在此手动调整。</p></div>',
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button><button type="submit" class="btn primary">保存</button>',
    onOk: async () => {
      try {
        await api('/api/admin/users/' + u.user_id, { method: 'PUT', body: { role: $('#ufRole').value, status: Number($('#ufStatus').value), credit_score: Number($('#ufCredit').value) } });
        closeModal();
        showNotice('用户信息已更新');
        loadAdminUsers();
      } catch (e) { /* ignore */ }
    },
  });
}

/* ---------------------------- 5.5 预约记录 / 停车记录 / 操作日志 ---------------------------- */
async function loadAdminReservations() {
  const status = state.filters.res_status || '';
  const q = new URLSearchParams();
  if (status) q.set('status', status);
  const d = await api('/api/admin/reservations?' + q.toString());
  state.serverOffset = parseDT(d.server_time) - Date.now();
  state.admin.reservations = d.list;
  const rows = d.list.map((r) =>
    '<tr><td class="strong">#' + r.res_id + '</td><td>' + esc(r.real_name) + ' <span class="muted">(' + esc(r.username) + ')</span></td>' +
      '<td><span class="mono strong">' + esc(r.space_no) + '</span> <span class="muted">' + esc(r.zone_name) + '</span></td>' +
      '<td class="plate">' + privateText(r.plate_no, 'plate_no', '/api/admin/reservations/' + r.res_id + '/plate') + '</td>' +
      '<td>' + fmtDTShort(r.start_time) + '</td><td>' + fmtDTShort(r.expire_time) + '</td>' +
      '<td>' + (r.status === 'pending' ? '<span class="mono" data-deadline="' + (nowTs() + Math.max(0, Number(r.remain_seconds)) * 1000) + '">--:--</span>' : '—') + '</td>' +
      '<td><span class="pill ' + r.status + '">' + RES_STATUS[r.status] + '</span></td></tr>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>全部预约记录（' + d.list.length + ' 条）</h3><div class="sub">待使用预约由定时事件每分钟检查过期</div></div>' +
      '<div class="toolbar"><select data-filter="res_status"><option value="">全部状态</option>' +
        Object.entries(RES_STATUS).map(([k, v]) => '<option value="' + k + '"' + (status === k ? ' selected' : '') + '>' + v + '</option>').join('') +
      '</select><button class="btn sm" data-act="refresh">刷新</button></div></div>' +
      (d.list.length ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>单号</th><th>用户</th><th>车位</th><th>车牌</th><th>开始</th><th>保留截止</th><th>剩余</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '<div class="empty">暂无预约记录</div>') + '</div>';
  startTicker();
}

async function loadAdminRecords() {
  const status = state.filters.rec_status || '';
  const q = new URLSearchParams();
  if (status) q.set('status', status);
  const d = await api('/api/admin/records?' + q.toString());
  state.admin.records = d.list;
  const rows = d.list.map((r) =>
    '<tr><td class="strong">#' + r.record_id + '</td><td>' + esc(r.real_name) + ' <span class="muted">(' + esc(r.username) + ')</span></td>' +
      '<td><span class="mono strong">' + esc(r.space_no) + '</span> <span class="muted">' + esc(r.zone_name) + '</span></td>' +
      '<td class="plate">' + privateText(r.plate_no, 'plate_no', '/api/admin/records/' + r.record_id + '/plate') + '</td>' +
      '<td>' + fmtDTShort(r.entry_time) + '</td><td>' + (r.exit_time ? fmtDTShort(r.exit_time) : '—') + '</td>' +
      '<td>' + (r.duration_minutes != null ? durationText(r.duration_minutes) : '—') + '</td><td class="num strong">' + money(r.fee) + '</td>' +
      '<td><span class="pill ' + r.status + '">' + REC_STATUS[r.status] + '</span> ' + (r.status === 'finished' ? '<span class="pill ' + r.pay_status + '">' + PAY_STATUS[r.pay_status] + '</span>' : '') + '</td>' +
      '<td class="muted">' + (r.res_id ? '#' + r.res_id : '—') + '</td></tr>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>全部停车记录（' + d.list.length + ' 条）</h3></div>' +
      '<div class="toolbar"><select data-filter="rec_status"><option value="">全部状态</option>' +
        Object.entries(REC_STATUS).map(([k, v]) => '<option value="' + k + '"' + (status === k ? ' selected' : '') + '>' + v + '</option>').join('') +
      '</select><button class="btn sm" data-act="refresh">刷新</button></div></div>' +
      (d.list.length ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>记录号</th><th>用户</th><th>车位</th><th>车牌</th><th>入场</th><th>离场</th><th>时长</th><th class="num">费用</th><th>状态</th><th>预约单</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '<div class="empty">暂无停车记录</div>') + '</div>';
}

async function loadAdminLogs() {
  const action = state.filters.log_action || '';
  const q = new URLSearchParams({ limit: 150 });
  if (action) q.set('action', action);
  const d = await api('/api/admin/logs?' + q.toString());
  state.admin.logs = d;
  const colorMap = { RESERVE: 'ok', CANCEL: 'cancelled', EXPIRE: 'expired', RES_USE: 'finished', OCCUPY: 'parking', EXIT: 'paid', SPACE_STATUS: 'neutral' };
  const rows = d.list.map((l) =>
    '<tr><td class="muted mono">' + l.log_id + '</td><td>' + esc(l.created_at) + '</td>' +
      '<td><span class="pill ' + (colorMap[l.action_type] || 'neutral') + '">' + esc(ACTION_LABEL[l.action_type] || l.action_type) + '</span></td>' +
      '<td>' + (l.username ? esc(l.username) : '<span class="muted">系统</span>') + '</td>' +
      '<td class="muted mono" style="font-size:12px">' + esc(l.actor) + '</td>' +
      '<td>' + esc(l.detail) + '</td></tr>').join('');
  const opts = '<option value="">全部动作</option>' + d.actions.map((a) => '<option value="' + a.action_type + '"' + (action === a.action_type ? ' selected' : '') + '>' + (ACTION_LABEL[a.action_type] || a.action_type) + ' (' + a.cnt + ')</option>').join('');
  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>操作日志（最近 ' + d.list.length + ' 条）</h3></div>' +
      '<div class="toolbar"><select data-filter="log_action">' + opts + '</select><button class="btn sm" data-act="refresh">刷新</button></div></div>' +
      (d.list.length ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>#</th><th>时间</th><th>动作</th><th>用户</th><th>数据库执行者</th><th>详情</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '<div class="empty">暂无日志</div>') + '</div>';
}

/* ---------------------------- 5.6 数据库对象与权限 ---------------------------- */
async function loadAdminDb() {
  const [obj, backups] = await Promise.all([api('/api/admin/db-objects'), api('/api/admin/backups')]);
  state.admin.db = obj;
  state.admin.backups = backups.list;
  renderAdminDb();
}

function renderAdminDb() {
  const o = state.admin.db;
  const r = o.runtime;
  const triggers = o.triggers.map((t) => '<li><span class="name">' + esc(t.trigger_name) + '</span><span class="desc">' + t.action_timing + ' ' + t.event_manipulation + ' ON ' + esc(t.event_object_table) + '</span></li>').join('');
  const procs = o.procedures.map((p) => '<li><span class="name">' + esc(p.routine_name) + '</span><span class="desc">' + esc(p.security_type) + ' · ' + esc(p.definer) + '</span></li>').join('');
  const views = o.views.map((v) => '<li><span class="name">' + esc(v.table_name) + '</span><span class="desc">DEFINER ' + esc(v.definer || '') + '</span></li>').join('');
  const tables = o.tables.map((t) => '<li><span class="name">' + esc(t.table_name) + '</span><span class="desc">' + t.rows + ' 行 · ' + esc(t.table_comment || '') + '</span></li>').join('');
  const events = o.events.map((e) => '<li><span class="name">' + esc(e.event_name) + '</span><span class="desc">每 ' + e.interval_value + ' ' + e.interval_field + ' · ' + esc(e.status) + ' · 上次执行 ' + esc(e.last_executed || '—') + '</span></li>').join('') || '<li><span class="muted">未读取到事件（需管理员账号权限）</span></li>';
  const grants = o.grants.map((g) => '<li>' + esc(g) + '</li>').join('');
  const accountCards = (o.account_grants || []).map((a) =>
    '<div class="kv" style="grid-column:1/-1"><div class="k">' + esc(a.account) + '</div>' +
      a.grants.map((g) => '<div class="v" style="font-weight:500;margin-top:5px;font-size:12px;color:var(--ink-2)">' + esc(g) + '</div>').join('') + '</div>').join('');
  const backups = (state.admin.backups || []).map((b) =>
    '<div class="backup-row"><span class="fname">' + esc(b.file) + '</span><span class="finfo">' + (b.size / 1024).toFixed(1) + ' KB · ' + esc(b.time) + '</span></div>').join('') || '<div class="muted" style="padding:10px 0;font-size:13px">还没有备份文件，点击上方“立即备份数据库”创建一个</div>';

  $('#view').innerHTML =
    '<div class="card"><div class="card-head"><div><h3>运行环境与权限</h3><div class="sub">当前读取对象使用的是 ' + esc(o.used_account) + ' 账号</div></div>' +
      '<div class="toolbar"><button class="btn sm" data-act="expire-now">手动处理过期预约</button><button class="btn primary sm" data-act="run-backup">立即备份数据库</button></div></div>' +
      '<div class="kv-grid">' +
        kv('数据库版本', r.ver) + kv('当前数据库', r.db) + kv('当前连接账号', r.cur_user) +
        kv('事务隔离级别', r.iso) + kv('事件调度器', String(r.ev_scheduler)) +
      '</div></div>' +
    '<div class="obj-grid">' +
      '<div class="card"><div class="card-head"><h3>数据表（' + o.tables.length + '）</h3></div><ul class="obj-list">' + tables + '</ul></div>' +
      '<div class="card"><div class="card-head"><h3>视图（' + o.views.length + '）</h3></div><ul class="obj-list">' + views + '</ul></div>' +
      '<div class="card"><div class="card-head"><h3>存储过程（' + o.procedures.length + '）</h3></div><ul class="obj-list">' + procs + '</ul></div>' +
      '<div class="card"><div class="card-head"><h3>触发器（' + o.triggers.length + '）</h3></div><ul class="obj-list">' + triggers + '</ul></div>' +
      '<div class="card"><div class="card-head"><h3>定时事件（' + o.events.length + '）</h3></div><ul class="obj-list">' + events + '</ul></div>' +
    '</div>' +
    '<div class="card"><div class="card-head"><div><h3>数据库账号与授权（SHOW GRANTS）</h3>' +
      '<div class="sub">最小权限设计：park_app 只能读表 + 执行存储过程；park_ops 的 DELETE 权限已被 REVOKE 回收</div></div>' +
      '<span class="pill neutral">' + (o.account_grants || []).length + ' 个账号 / 角色</span></div>' +
      '<div class="kv-grid">' + accountCards + '</div></div>' +
    '<div class="obj-grid">' +
      '<div class="card"><div class="card-head"><div><h3>当前连接所用管理员账号授权</h3><div class="sub">用于读取数据库对象与执行备份</div></div></div><ul class="grants">' + grants + '</ul></div>' +
      '<div class="card"><div class="card-head"><div><h3>数据备份</h3><div class="sub">mysqldump --single-transaction --routines --triggers --events</div></div>' +
        '<span class="pill neutral">backup/backups</span></div><div style="padding:6px 22px 18px">' + backups + '</div></div>' +
    '</div>';
}

function kv(k, v) {
  return '<div class="kv"><div class="k">' + k + '</div><div class="v">' + esc(v) + '</div></div>';
}

/* ============================ 6. 定时器 / 刷新 / 事件委托 ============================ */
function stopTicker() {
  if (state.ticker) { clearInterval(state.ticker); state.ticker = null; }
}

/** 每秒更新页面上的倒计时、停车时长与预估费用 */
function startTicker() {
  stopTicker();
  if (!document.querySelector('[data-deadline],[data-since],[data-fee]')) return;
  const tick = () => {
    const now = nowTs();
    $$('[data-deadline]').forEach((el) => {
      const left = Math.floor((Number(el.dataset.deadline) - now) / 1000);
      if (left <= 0) {
        el.textContent = '已超时';
        el.style.color = 'var(--red)';
      } else {
        const m = Math.floor(left / 60), s = left % 60;
        el.textContent = m + ' 分 ' + pad2(s) + ' 秒';
      }
    });
    $$('[data-since]').forEach((el) => {
      const sec = Math.max(0, Math.floor((now - Number(el.dataset.since)) / 1000));
      const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
      el.textContent = pad2(h) + ':' + pad2(m) + ':' + pad2(s);
    });
    $$('[data-fee]').forEach((el) => {
      const since = Number(el.dataset.since), rate = Number(el.dataset.rate);
      const mins = Math.max(0, Math.floor((now - since) / 60000));
      el.textContent = feeCalc(rate, mins).toFixed(2);
    });
    $$('[data-billed]').forEach((el) => {
      const since = Number(el.dataset.since);
      const mins = Math.max(0, Math.floor((now - since) / 60000));
      el.textContent = durationText(mins) + (mins <= 15 ? '（免费时段）' : '');
    });
  };
  tick();
  state.ticker = setInterval(tick, 1000);
}

function showHelpModal() {
  const isAdmin = PORTAL === 'admin' || (state.user && state.user.role === 'admin');
  const steps = isAdmin ? [
    ['管理员登录', '点击演示账号 <b>管理员 admin</b> 快速填入（密码 <code>123456</code>）。'],
    ['维护基础数据', '先在「区域管理」设置区域楼层，再在「车位管理」选择区域、填写数字序号；车位自动继承楼层，维护中的车位不开放预约；「用户管理」可调整角色、启用状态、信用分或重置密码。'],
    ['配置校区地图坐标', '「校区地图」展示鉴湖校区底图与各停车场实时余位。新增区域后点「地图点选」在图上放位置，或「手动输入」经纬度（经度 114.3398~114.3479，纬度 30.5112~30.5165）；未定位区域会列出提示。'],
    ['跟踪业务记录', '「预约记录」「停车记录」「操作日志」展示全部用户数据，日志由触发器自动写入。'],
    ['查看数据库与备份', '「数据库对象与权限」可查看表、视图、存储过程、触发器、事件和账号授权，点击「立即备份数据库」导出到 <code>backup/backups</code>。'],
    ['个人资料', '在「个人资料」可修改本人真实姓名、手机号和登录密码（需验证原密码）。'],
    ['异常与恢复', '「手动处理过期预约」可立刻清理超时预约；恢复数据可执行 <code>.\\backup\\restore.ps1</code>（先核对目标实例和指定备份文件，恢复会覆盖同名对象）。'],
  ] : [
    ['登录或注册', '车主入口可使用 <b>user1~user6</b> 演示账号（密码 <code>123456</code>），或切换「注册车主」注册；管理员请使用独立的管理员入口。每个标签页独立登录。'],
    ['先绑定车辆', '在「我的车辆」点「＋ 绑定车辆」，填写车牌号、车辆类型与品牌（最多 5 辆）。预约与入场都需要选择已绑定车辆。'],
    ['直接智能推荐', '登录后默认进入「智能推荐」：系统按车型匹配（新能源车优先充电位）、历史偏好、实时余位与价格给出最佳推荐车位和备选方案，点「一键预约」确认车辆与保留时长即可；待使用预约或正在停车时会提示先处理。'],
    ['想自己挑时再看详细车位', '在主推荐或导航点「查看详细车位」进入「车位总览」，可按区域、楼层、类型筛选绿色<b>空闲</b>车位并点「预约」；车位变为<b>已预约</b>并显示保留倒计时。'],
    ['在地图上找车场', '「校区地图」按鉴湖校区底图标注各停车场：绿=充足、黄=较少、橙=紧张、红=已满，B1 为地下车库。点击地图标记可看实时余位与空闲车位号，直接点车位号预约，或「查看该区全部车位」。'],
    ['凭预约入场', '在「我的预约」或首页横幅点「立即入场占用」，须使用预约时绑定的同一辆车；也可在空闲车位直接点「占用」临时停车。'],
    ['离场结算', '在「我的停车」查看实时预估费用，点「离场结算」并确认，系统完成结算并释放车位。'],
    ['个人资料', '在「个人资料」可修改本人真实姓名、手机号和登录密码（需验证原密码）。'],
  ];
  let body =
    '<div class="guide-intro">欢迎使用 ParkGo 智慧停车管理系统！按下面 ' + steps.length + ' 步操作，几分钟即可熟悉' +
    (isAdmin ? '后台管理与数据备份' : '预约 → 入场 → 结算') + '全流程。</div>' +
    '<div class="guide-steps">' + steps.map((s, i) =>
      '<div class="guide-step"><span class="guide-num">' + String(i + 1).padStart(2, '0') + '</span>' +
      '<div><h4>' + s[0] + '</h4><p>' + s[1] + '</p></div></div>').join('') + '</div>' +
    '<div class="guide-grid">' +
      '<div class="guide-card"><h4>车位状态</h4><ul>' +
        '<li><span class="pill free">空闲</span> 可预约或直接占用</li>' +
        '<li><span class="pill reserved">已预约</span> 等待车辆入场</li>' +
        '<li><span class="pill occupied">占用中</span> 正在停放并计费</li>' +
        '<li><span class="pill maintenance">维护中</span> 暂停使用</li></ul></div>' +
      '<div class="guide-card"><h4>计费与规则</h4><ul>' +
        '<li><b>15 分钟内免费</b>，之后按小时向上取整</li>' +
        '<li>预约超时未入场自动过期并<b>扣 5 分信用分</b></li>' +
        '<li>数据库行锁保证同一车位不会被重复预约</li>' +
        '<li>数据每 30 秒自动刷新，费用与倒计时每秒更新</li></ul></div>' +
    '</div>' +
    '<div class="guide-faq">' +
      '<div><b>忘记密码？</b><span>可在「个人资料」凭原密码自行修改，或请管理员在「用户管理」中把任意账号密码重置为 123456。</span></div>' +
      '<div><b>预约后无法入场？</b><span>需使用预约时绑定的同一辆车、同一车位，且仍在保留时间内。</span></div>' +
    '</div>';
  if (!isAdmin) {
    body += '<div class="guide-intro" style="margin-top:4px">想了解管理端（区域/车位/用户管理、统计报表、数据库对象与备份）？可用演示账号 <b>admin / 123456</b> 登录后点顶栏「使用说明」查看。</div>';
  }
  openModal({
    title: '系统使用说明',
    sub: '第一次使用 · 快速上手指南',
    cls: 'guide',
    body,
    foot: '<button type="button" class="btn primary" data-act="close-modal">知道了</button>',
  });
}

/* ---------------------------- 个人资料 ---------------------------- */
function loadProfile() {
  const u = state.user || {};
  const roleText = u.role === 'admin' ? '系统管理员' : '认证车主';
  $('#view').innerHTML =
    '<div class="card card-pad" style="display:flex;align-items:center;gap:18px;border-left:4px solid var(--brand);background:linear-gradient(90deg,#f2fbf8,#fff)">' +
      '<div class="avatar" style="width:56px;height:56px;border-radius:16px;font-size:22px">' + esc((u.real_name || u.username || 'U').slice(0, 1)) + '</div>' +
      '<div style="flex:1"><h3 style="margin-bottom:4px">' + esc(u.real_name || '') + ' <span class="pill ' + (u.role === 'admin' ? 'admin' : 'owner') + '" style="vertical-align:middle">' + roleText + '</span></h3>' +
        '<div class="muted">登录名 <span class="mono">' + esc(u.username || '') + '</span> · 注册于 ' + esc(u.created_at || '—') + '</div></div>' +
      '<span class="pill ' + (Number(u.credit_score) < 80 ? 'warn' : 'free') + '">信用分 ' + esc(u.credit_score) + '</span></div>' +
    '<div class="obj-grid">' +
      '<div class="card"><div class="card-head"><div><h3>基本资料</h3></div></div>' +
        '<form id="profileForm" class="modal-body" style="padding:18px 22px 22px">' +
          '<div class="field"><label>登录名（不可修改）</label><input type="text" value="' + esc(u.username || '') + '" disabled></div>' +
          '<div class="field"><label>真实姓名</label><input type="text" id="pfRealName" value="' + esc(u.real_name || '') + '" maxlength="30" required></div>' +
          '<div class="field"><label>手机号</label>' + privateInput('pfPhone', u.phone || '', 'phone', '/api/me/private', true) + '</div>' +
          '<div style="display:flex;justify-content:flex-end;margin-top:4px"><button type="submit" class="btn primary">保存资料</button></div>' +
        '</form></div>' +
      '<div class="card"><div class="card-head"><div><h3>修改密码</h3></div></div>' +
        '<form id="pwdForm" class="modal-body" style="padding:18px 22px 22px">' +
          '<div class="field"><label>原密码</label><input type="password" id="pfOldPwd" required placeholder="请输入当前密码"></div>' +
          '<div class="field"><label>新密码</label><input type="password" id="pfNewPwd" required placeholder="不少于 6 位"></div>' +
          '<div class="field"><label>确认新密码</label><input type="password" id="pfNewPwd2" required placeholder="再次输入新密码"></div>' +
          '<div style="display:flex;justify-content:flex-end;margin-top:4px"><button type="submit" class="btn">更新密码</button></div>' +
        '</form></div>' +
    '</div>';
  $('#profileForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    let phone = privateInputValue($('#pfPhone'));
    if (!/^1[3-9]\d{9}$/.test(phone) && phone === maskPhone(u.phone)) {
      try { phone = (await api('/api/me/private', { silent: true })).phone || phone; } catch (err) { /* ignore */ }
    }
    try {
      const d = await api('/api/me/profile', {
        method: 'PUT',
        body: { real_name: $('#pfRealName').value.trim(), phone },
      });
      state.user = d.user;
      $('#userName').textContent = d.user.real_name + '（' + d.user.username + '）';
      $('#avatar').textContent = (d.user.real_name || d.user.username || 'U').slice(0, 1);
      showNotice('个人资料已保存');
      loadProfile();
    } catch (err) { /* showNotice 已提示 */ }
  });
  $('#pwdForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const newPwd = $('#pfNewPwd').value;
    if (newPwd !== $('#pfNewPwd2').value) return showNotice('两次输入的新密码不一致', 'warn');
    try {
      let phone = privateInputValue($('#pfPhone'));
      if (!/^1[3-9]\d{9}$/.test(phone) && phone === maskPhone(u.phone)) {
        try { phone = (await api('/api/me/private', { silent: true })).phone || phone; } catch (err) { /* ignore */ }
      }
      const d = await api('/api/me/profile', {
        method: 'PUT',
        body: {
          real_name: $('#pfRealName').value.trim(),
          phone,
          old_password: $('#pfOldPwd').value,
          new_password: newPwd,
        },
      });
      state.user = d.user;
      showNotice('密码已更新，请使用新密码登录');
      $('#pfOldPwd').value = '';
      $('#pfNewPwd').value = '';
      $('#pfNewPwd2').value = '';
      loadProfile();
    } catch (err) { /* showNotice 已提示 */ }
  });
}

/* ---------------------------- 校区地图（车主端 / 管理端共用） ---------------------------- */
const MAP_TONE_LABEL = { free: '充足', busy: '较少', low: '紧张', full: '已满', none: '无车位' };
function mapZoneTone(z) {
  if (!Number(z.total_cnt || 0)) return 'none';
  if (Number(z.free_cnt || 0) <= 0) return 'full';
  if (Number(z.free_rate) < 20) return 'low';
  if (Number(z.free_rate) < 50) return 'busy';
  return 'free';
}
function mapRateRange(z) {
  if (z.min_rate == null) return '暂无计费车位';
  return Number(z.min_rate) === Number(z.max_rate) ? money(z.min_rate) + '/小时' : money(z.min_rate) + '–' + money(z.max_rate) + '/小时';
}
function mapMarkerHtml(z, cfg) {
  const tone = mapZoneTone(z);
  const b1 = Number(z.floor_level) < 0;
  const placing = state.map.placing && Number(state.map.placing) === Number(z.zone_id);
  const remain = Number(z.total_cnt) ? '余 ' + z.free_cnt + '/' + z.total_cnt : '暂无车位';
  const tip = z.zone_name + ' · ' + remain + ' 位 · ' + mapRateRange(z) + (z.location_desc ? ' · ' + z.location_desc : '');
  return '<button type="button" class="map-marker tone-' + tone + (b1 ? ' is-b1' : '') + (placing ? ' is-target' : '') + '"' +
    ' data-act="map-marker" data-id="' + z.zone_id + '" style="left:' + (z.x / cfg.width * 100).toFixed(3) + '%;top:' + (z.y / cfg.height * 100).toFixed(3) + '%"' +
    ' title="' + esc(tip) + '" aria-label="' + esc(z.zone_name + '，' + remain) + '">' +
      (b1 ? '<span class="mm-ring" aria-hidden="true"></span>' : '') +
      '<span class="mm-pin"><b>P</b>' + (b1 ? '<i class="mm-badge">B1</i>' : '') + '</span>' +
      '<span class="mm-tip"><b>' + esc(z.zone_code) + '区</b><em>' + remain + '</em></span>' +
    '</button>';
}
function mapAdminTableHtml(zones, cfg) {
  const located = zones.filter((z) => z.lng != null && z.lat != null && z.in_range).length;
  const rows = zones.map((z) => {
    const has = z.lng != null && z.lat != null;
    const placing = state.map.placing && Number(state.map.placing) === Number(z.zone_id);
    const coord = has ? '<span class="mono">' + Number(z.lng).toFixed(6) + ', ' + Number(z.lat).toFixed(6) + '</span>' : '<span class="muted">—</span>';
    const pos = !has ? '<span class="pill maintenance">未定位</span>'
      : z.in_range ? '<span class="mono muted">' + z.x + ', ' + z.y + ' px</span>'
      : '<span class="pill occupied">超出地图范围</span>';
    return '<tr' + (placing ? ' class="is-placing-row"' : '') + '>' +
      '<td><span class="strong">' + esc(z.zone_name) + '</span><div class="muted" style="font-size:12px">' + floorLabel(z.floor_level) + ' · ' + Number(z.total_cnt || 0) + ' 个车位</div></td>' +
      '<td>' + coord + '</td>' +
      '<td>' + pos + '</td>' +
      '<td><div class="actions">' +
        '<button class="btn xs' + (placing ? ' primary' : '') + '" data-act="map-pick" data-id="' + z.zone_id + '">' + (placing ? '等待点选…' : '地图点选') + '</button>' +
        '<button class="btn xs" data-act="map-edit-coord" data-id="' + z.zone_id + '">手动输入</button>' +
        '<button class="btn xs danger" data-act="map-clear-coord" data-id="' + z.zone_id + '" data-name="' + esc(z.zone_name) + '"' + (has ? '' : ' disabled') + '>清除</button>' +
      '</div></td></tr>';
  }).join('');
  return '<div class="card campus-map-table">' +
    '<div class="card-head"><div><h3>区域坐标管理（' + zones.length + ' 个区域，已定位 ' + located + ' 个）</h3>' +
      '<div class="sub">新增停车场：在「区域管理」建好区域后回到这里，点「地图点选」直接在图上放位置，或「手动输入」经纬度；坐标保存在 parking_zone.lng / lat</div></div></div>' +
    '<div class="table-wrap"><table class="tbl"><thead><tr><th>区域</th><th>经纬度（GCJ-02）</th><th>图上位置</th><th>操作</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
    '<div class="map-coord-hint">底图坐标范围：经度 <span class="mono">' + cfg.west + ' ~ ' + cfg.east + '</span>，纬度 <span class="mono">' + cfg.south + ' ~ ' + cfg.north + '</span>。' +
      '换算：x = (lng − ' + cfg.west + ') ÷ ' + (cfg.east - cfg.west).toFixed(4) + ' × ' + cfg.width + '，y = (' + cfg.north + ' − lat) ÷ ' + (cfg.north - cfg.south).toFixed(4) + ' × ' + cfg.height + '（像素）。</div>' +
  '</div>';
}
async function loadMap() {
  const d = await api('/api/map/zones', { silent: true });
  const keep = state.map.placing && d.zones.some((z) => Number(z.zone_id) === Number(state.map.placing));
  state.map = { zones: d.zones, cfg: d.map, placing: keep ? state.map.placing : null, freeSpaces: [], server_time: d.server_time };
  if (state.tab === 'map' || state.tab === 'admin-map') renderMapPage();
}
function renderMapPage() {
  if (state.tab !== 'map' && state.tab !== 'admin-map') return;
  const cfg = state.map.cfg;
  if (!cfg) return;
  const isAdmin = state.user.role === 'admin';
  const zones = state.map.zones || [];
  const placed = zones.filter((z) => z.x != null && z.in_range);
  const unplaced = zones.filter((z) => !(z.x != null && z.in_range));
  const placingZone = state.map.placing ? zones.find((z) => Number(z.zone_id) === Number(state.map.placing)) : null;
  const legend = '<div class="map-legend" aria-label="图例">' +
    '<span><i class="lg-dot tone-free"></i>充足 ≥50%</span>' +
    '<span><i class="lg-dot tone-busy"></i>较少 20–50%</span>' +
    '<span><i class="lg-dot tone-low"></i>紧张 &lt;20%</span>' +
    '<span><i class="lg-dot tone-full"></i>已满</span>' +
    '<span><i class="lg-dot tone-none"></i>无车位</span>' +
    '<span><i class="lg-b1">B1</i>地下车库</span></div>';
  const banner = placingZone
    ? '<div class="map-pick-banner">在地图上点击，为「' + esc(placingZone.zone_name) + '」选择位置<button type="button" class="btn" data-act="map-cancel-pick">取消点选</button></div>'
    : '';
  const stage = '<div class="campus-map-stage' + (placingZone ? ' is-placing' : '') + '" id="mapStage" data-act="map-stage">' +
    '<img class="campus-map-img" src="' + esc(cfg.file) + '" alt="' + esc(cfg.name) + '示意底图" draggable="false">' +
    placed.map((z) => mapMarkerHtml(z, cfg)).join('') +
    banner +
    '<div class="campus-map-note">示意底图 · 非精确测绘</div>' +
  '</div>';
  const ownerHint = unplaced.length && !isAdmin
    ? '<div class="map-unplaced">另有 ' + unplaced.length + ' 个区域尚未在地图上标注：' + unplaced.map((z) => esc(z.zone_name)).join('、') +
      ' <button type="button" class="btn xs" data-act="nav" data-tab="spaces">去车位总览查看</button></div>'
    : '';
  const card = '<div class="card campus-map-card">' +
    '<div class="campus-map-head">' +
      '<div><h3>' + esc(cfg.name) + ' · 停车场地图</h3>' +
      '<div class="sub">' + (isAdmin ? '标记显示各区实时车位；下方表格可维护坐标，新增停车场只需设置经纬度即可落点' : '标记颜色表示实时空闲率，点击标记查看空闲车位并预约 · 每 30 秒自动刷新') + '</div></div>' +
      legend +
    '</div>' + stage + ownerHint +
  '</div>';
  $('#view').innerHTML = '<div class="campus-map-wrap">' + card + (isAdmin ? mapAdminTableHtml(zones, cfg) : '') + '</div>';
}
async function openMapZoneModal(zoneId) {
  const z = (state.map.zones || []).find((x) => Number(x.zone_id) === Number(zoneId));
  if (!z) return;
  const isAdmin = state.user.role === 'admin';
  let freeSpaces = [];
  try { freeSpaces = (await api('/api/spaces?zone_id=' + z.zone_id + '&status=free', { silent: true })).list; } catch (e) { /* 仅影响快捷预约列表 */ }
  state.map.freeSpaces = freeSpaces;
  const tone = mapZoneTone(z);
  const stats = [
    ['空闲', z.free_cnt, 'c-free'], ['已预约', z.reserved_cnt, 'c-res'], ['占用中', z.occupied_cnt, 'c-occ'],
    ['维护中', z.maintenance_cnt, 'c-mnt'], ['总车位', z.total_cnt, ''],
  ].map(([label, val, cls]) => '<div><b class="' + cls + '">' + Number(val || 0) + '</b><span>' + label + '</span></div>').join('');
  const chips = freeSpaces.length
    ? '<div class="map-space-chips">' + freeSpaces.slice(0, 24).map((sp) => isAdmin
        ? '<span class="map-space-chip static" title="' + esc(SPACE_TYPE[sp.space_type] + ' · ' + money(sp.hourly_rate) + '/小时') + '">' + esc(sp.space_no) + '</span>'
        : '<button type="button" class="map-space-chip" data-act="map-reserve" data-id="' + sp.space_id + '" title="' + esc(SPACE_TYPE[sp.space_type] + ' · ' + money(sp.hourly_rate) + '/小时，点击预约') + '">' + esc(sp.space_no) + '</button>').join('') +
      (freeSpaces.length > 24 ? '<span class="muted">…共 ' + freeSpaces.length + ' 个空闲</span>' : '') + '</div>'
    : '<div class="empty" style="padding:14px 0">该区域当前没有空闲车位</div>';
  const loc = [z.location_desc || '—', floorLabel(z.floor_level), mapRateRange(z)].join(' · ');
  const body =
    '<div class="map-modal-head">' +
      '<span class="map-modal-pin tone-' + tone + '">P</span>' +
      '<div><div class="map-modal-title">' + esc(z.zone_name) + ' <span class="pill ' + (tone === 'free' ? 'free' : tone === 'busy' || tone === 'low' ? 'reserved' : tone === 'none' ? 'maintenance' : 'occupied') + '">' + MAP_TONE_LABEL[tone] + '</span></div>' +
      '<div class="muted" style="font-size:12.5px">' + esc(loc) + '</div></div>' +
    '</div>' +
    '<div class="map-modal-stats">' + stats + '</div>' +
    '<div class="field"><label>' + (isAdmin ? '当前空闲车位（共 ' + freeSpaces.length + ' 个）' : '当前空闲车位（点击车位号直接预约，共 ' + freeSpaces.length + ' 个）') + '</label>' + chips + '</div>';
  const foot = isAdmin
    ? '<button type="button" class="btn" data-act="close-modal">关闭</button>' +
      '<button type="button" class="btn" data-act="map-pick" data-id="' + z.zone_id + '">在地图上点选位置</button>' +
      '<button type="button" class="btn primary" data-act="map-goto-admin-spaces" data-id="' + z.zone_id + '">查看该区车位管理 →</button>'
    : '<button type="button" class="btn" data-act="close-modal">关闭</button>' +
      '<button type="button" class="btn primary" data-act="map-goto-zone" data-id="' + z.zone_id + '" data-floor="' + Number(z.floor_level || 0) + '">查看该区全部车位 →</button>';
  openModal({ title: esc(z.zone_name), sub: '校区地图 · 实时车位与快捷预约', cls: 'map-zone-modal', body, foot });
}
function openCoordModal(zoneId, preset) {
  const z = (state.map.zones || []).find((x) => Number(x.zone_id) === Number(zoneId));
  if (!z) return;
  const cfg = state.map.cfg;
  const picked = !!(preset && preset.picked);
  const lng = preset && preset.lng != null ? preset.lng : (z.lng != null ? z.lng : '');
  const lat = preset && preset.lat != null ? preset.lat : (z.lat != null ? z.lat : '');
  openModal({
    title: (picked ? '确认落点：' : '设置坐标：') + esc(z.zone_name),
    sub: '经度 ' + cfg.west + ' ~ ' + cfg.east + '，纬度 ' + cfg.south + ' ~ ' + cfg.north + '（GCJ-02，校区近似坐标）',
    body: '<div class="field-row">' +
        '<div class="field"><label>经度 lng</label><input type="number" id="cfLng" step="0.000001" min="-180" max="180" value="' + esc(lng) + '" placeholder="如 114.3441" required></div>' +
        '<div class="field"><label>纬度 lat</label><input type="number" id="cfLat" step="0.000001" min="-90" max="90" value="' + esc(lat) + '" placeholder="如 30.5134" required></div>' +
      '</div>' +
      '<p class="form-hint">' + (picked ? '已根据点击位置自动换算经纬度，确认无误后保存。' : '保存后该区域会立即出现在校区地图对应位置；若不想填写数字，可在表格中点「地图点选」。') + '</p>',
    foot: '<button type="button" class="btn" data-act="close-modal">取消</button><button type="submit" class="btn primary">保存坐标</button>',
    onOk: async () => {
      const lngText = $('#cfLng').value.trim();
      const latText = $('#cfLat').value.trim();
      if (lngText === '' || latText === '') return showNotice('请同时填写经度和纬度；如需移除地图位置请点「清除」', 'warn');
      try {
        const d = await api('/api/admin/zones/' + z.zone_id + '/coords', { method: 'PUT', body: { lng: Number(lngText), lat: Number(latText) } });
        closeModal();
        state.map.placing = null;
        showNotice(d.msg || '坐标已保存');
        await loadMap();
      } catch (e) { /* showNotice 已提示，保留弹窗便于修改 */ }
    },
  });
}

/* ---------------------------- Tab 调度 ---------------------------- */
const LOADERS = {
  'recommend': loadRecommendation,
  'spaces': loadOwnerSpaces,
  'map': loadMap,
  'reservations': loadMyReservations,
  'parking': loadMyParking,
  'vehicles': loadVehicles,
  'dashboard': loadDashboard,
  'admin-spaces': loadAdminSpaces,
  'admin-map': loadMap,
  'admin-zones': loadAdminZones,
  'admin-users': loadAdminUsers,
  'admin-res': loadAdminReservations,
  'admin-rec': loadAdminRecords,
  'admin-logs': loadAdminLogs,
  'admin-db': loadAdminDb,
  'profile': loadProfile,
};

async function switchTab(key) {
  if (!LOADERS[key]) key = 'spaces';
  state.tab = key;
  state.filters = { zone_id: '', type: '', status: '', keyword: '', floor_level: '', res_status: '', rec_status: '', log_action: '' };
  stopTicker();
  renderNav();
  const head = TAB_HEAD[key] || ['', ''];
  $('#pageTitle').textContent = head[0];
  $('#pageSub').textContent = head[1];
  $('#view').innerHTML = '<div class="skeleton"></div><div class="skeleton" style="height:220px"></div>';
  try {
    await LOADERS[key]();
  } catch (e) {
    if (state.tab !== key) return;
    if (e.status === 401) return;
    $('#view').innerHTML = '<div class="card"><div class="empty"><span class="big">⚠️</span>' + esc(e.message) + '<br><button class="btn sm" style="margin-top:12px" data-act="refresh">重试</button></div></div>';
  }
}

function reloadTab() {
  if (state.tab === 'spaces' || state.tab === 'reservations' || state.tab === 'parking') {
    return switchTab(state.tab);
  }
  return switchTab(state.tab);
}

/* ---------------------------- 事件委托 ---------------------------- */
const ACTIONS = {
  'toggle-private': (el) => togglePrivate(el),
  'nav': (el) => { if (el.dataset.tab !== state.tab) { if (el.dataset.tab === 'recommend') state.recVehicle = null; switchTab(el.dataset.tab); } },
  'refresh': () => reloadTab(),
  'close-modal': () => closeModal(),
  'modal-mask': (el, e) => { if (e.target === el) closeModal(); },

  /* 车主：智能推荐 */
  'rec-reserve': (el) => openRecommendReserveModal(Number(el.dataset.idx || 0)),
  'rec-refresh': () => { loadRecommendation().catch(() => {}); },

  /* 车主：车位操作 */
  'select-floor': (el) => { state.selectedFloor = Number(el.dataset.floor); renderOwnerSpaces(); },
  'open-reserve': (el) => openReserveModal(el.dataset.id),
  'open-occupy': (el) => openOccupyModal(el.dataset.id),
  'enter-reserved': (el) => {
    let vehicleId = el.dataset.vehicle;
    let spaceId = el.dataset.space;
    let resId = el.dataset.res;
    const r = (state.myRes || []).find((x) => Number(x.res_id) === Number(resId));
    if (r) { vehicleId = r.vehicle_id; spaceId = r.space_id; }
    enterReserved(spaceId, vehicleId, resId);
  },
  'cancel-res': (el) => cancelReservation(el.dataset.id, el.dataset.space),
  'exit-park': (el) => exitParking(el.dataset.id, el.dataset.plate),

  /* 车主：车辆 */
  'add-vehicle': () => vehicleModal(null),
  'edit-vehicle': (el) => { const v = state.vehicles.find((x) => Number(x.vehicle_id) === Number(el.dataset.id)); if (v) vehicleModal(v); },
  'del-vehicle': (el) => confirmModal({
    title: '删除车辆',
    html: '确定删除车辆 <b>' + esc(el.dataset.plate) + '</b> 吗？',
    okText: '确认删除', okClass: 'danger',
    onOk: async () => {
      try { await api('/api/vehicles/' + el.dataset.id, { method: 'DELETE' }); closeModal(); showNotice('车辆已删除'); loadVehicles(); }
      catch (e) { closeModal(); }
    },
  }),

  /* 管理员：车位 */
  'add-space': () => spaceFormModal(null),
  'edit-space': (el) => { const s = (state.admin.spaces || []).find((x) => Number(x.space_id) === Number(el.dataset.id)); if (s) spaceFormModal(s); },
  'toggle-maint': (el) => toggleMaintenance(el.dataset.id),
  'search-spaces': () => { state.filters.keyword = $('[data-filter-input=keyword]')?.value.trim() || ''; loadAdminSpaces(); },
  'del-space': (el) => confirmModal({
    title: '删除车位 ' + el.dataset.no,
    html: '确定删除车位 <b>' + esc(el.dataset.no) + '</b> 吗？存在预约或停车记录的车位无法删除（可改为“维护”下架）。',
    okText: '确认删除', okClass: 'danger',
    onOk: async () => {
      try { await api('/api/admin/spaces/' + el.dataset.id, { method: 'DELETE' }); closeModal(); showNotice('车位已删除'); loadAdminSpaces(); }
      catch (e) { closeModal(); }
    },
  }),

  /* 管理员：区域 */
  'add-zone': () => zoneModal(null),
  'edit-zone': (el) => zoneModal(el.dataset.id),
  'del-zone': (el) => confirmModal({
    title: '删除区域',
    html: '确定删除区域 <b>' + esc(el.dataset.name) + '</b> 吗？区域下仍有车位时会被拒绝。',
    okText: '确认删除', okClass: 'danger',
    onOk: async () => {
      try { await api('/api/admin/zones/' + el.dataset.id, { method: 'DELETE' }); closeModal(); showNotice('区域已删除'); state.zones = []; loadAdminZones(); }
      catch (e) { closeModal(); }
    },
  }),

  /* ---------------------------- 校区地图 ---------------------------- */
  'map-marker': (el) => { if (!state.map.placing) openMapZoneModal(el.dataset.id); },
  'map-stage': (el, e) => {
    const zoneId = state.map.placing;
    const cfg = state.map.cfg;
    if (!zoneId || !cfg || state.user?.role !== 'admin') return;
    const img = el.querySelector('.campus-map-img');
    if (!img) return;
    const rect = img.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const rx = (e.clientX - rect.left) / rect.width;
    const ry = (e.clientY - rect.top) / rect.height;
    if (rx < 0 || rx > 1 || ry < 0 || ry > 1) return;
    const lng = Number((cfg.west + rx * (cfg.east - cfg.west)).toFixed(6));
    const lat = Number((cfg.north - ry * (cfg.north - cfg.south)).toFixed(6));
    openCoordModal(zoneId, { lng, lat, picked: true });
  },
  'map-pick': (el) => {
    state.map.placing = Number(el.dataset.id);
    closeModal();
    renderMapPage();
    const stage = $('#mapStage');
    if (stage) {
      // 顶栏为 sticky（约 92px），滚动时预留出顶部空间，保证「点选提示条」不被遮挡
      const top = stage.getBoundingClientRect().top + window.scrollY - 110;
      window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
    }
  },
  'map-cancel-pick': () => { state.map.placing = null; renderMapPage(); },
  'map-edit-coord': (el) => openCoordModal(el.dataset.id, null),
  'map-clear-coord': (el) => confirmModal({
    title: '清除区域坐标',
    html: '确定清除 <b>' + esc(el.dataset.name) + '</b> 的地图坐标吗？清除后该区域不再显示在地图上（车位、预约与停车记录不受影响）。',
    okText: '确认清除', okClass: 'danger',
    onOk: async () => {
      try {
        await api('/api/admin/zones/' + el.dataset.id + '/coords', { method: 'PUT', body: { lng: null, lat: null } });
        closeModal();
        state.map.placing = null;
        showNotice('已清除坐标');
        await loadMap();
      } catch (e) { closeModal(); }
    },
  }),
  'map-reserve': (el) => {
    const sp = (state.map.freeSpaces || []).find((s) => Number(s.space_id) === Number(el.dataset.id));
    if (!sp) return;
    state.spaces = (state.map.freeSpaces || []).filter((s) => Number(s.zone_id) === Number(sp.zone_id));
    openReserveModal(sp.space_id);
  },
  'map-goto-zone': async (el) => {
    const id = el.dataset.id;
    const floor = Number(el.dataset.floor || 0);
    closeModal();
    await switchTab('spaces');
    if (state.tab !== 'spaces') return;
    state.filters.zone_id = String(id);
    state.selectedFloor = floor;
    renderOwnerSpaces();
  },
  'map-goto-admin-spaces': async (el) => {
    const id = el.dataset.id;
    closeModal();
    await switchTab('admin-spaces');
    if (state.tab !== 'admin-spaces') return;
    state.filters.zone_id = String(id);
    loadAdminSpaces();
  },

  /* 管理员：用户 */
  'edit-user': (el) => userModal(el.dataset.id),
  'reset-pwd': (el) => confirmModal({
    title: '重置密码',
    html: '确定将用户 <b>' + esc(el.dataset.name) + '</b> 的密码重置为 <b>123456</b> 吗？会重新生成随机盐值。',
    okText: '确认重置',
    onOk: async () => {
      try { await api('/api/admin/users/' + el.dataset.id + '/reset-password', { method: 'POST' }); closeModal(); showNotice('密码已重置为 123456'); }
      catch (e) { closeModal(); }
    },
  }),

  /* 管理员：数据库 */
  'expire-now': async () => {
    try { const d = await api('/api/admin/expire-now', { method: 'POST' }); showNotice('已处理超时预约 ' + d.expired + ' 条'); reloadTab(); } catch (e) { /* ignore */ }
  },
  'run-backup': async () => {
    try { const d = await api('/api/admin/backup', { method: 'POST' }); showNotice('备份成功：' + d.file); loadAdminDb(); } catch (e) { /* ignore */ }
  },
};

document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  const act = el.dataset.act;
  if (ACTIONS[act]) {
    if (el.tagName === 'A' || el.tagName === 'BUTTON') e.preventDefault();
    if (el.disabled) return;
    ACTIONS[act](el, e);
  }
});

document.addEventListener('change', (e) => {
  const recSel = e.target.closest && e.target.closest('#recVehicleSelect');
  if (recSel) { state.recVehicle = recSel.value || null; loadRecommendation().catch(() => {}); return; }
  const el = e.target.closest('[data-filter]');
  if (!el) return;
  const key = el.dataset.filter;
  if (key === 'zone_id' || key === 'type' || key === 'status' || key === 'floor_level') {
    state.filters[key] = el.value;
    if (state.tab === 'spaces') renderOwnerSpaces();
    else if (state.tab === 'admin-spaces') loadAdminSpaces();
  } else if (key === 'res_status') {
    state.filters.res_status = el.value; loadAdminReservations();
  } else if (key === 'rec_status') {
    state.filters.rec_status = el.value; loadAdminRecords();
  } else if (key === 'log_action') {
    state.filters.log_action = el.value; loadAdminLogs();
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeModal();
  const inp = e.target.closest && e.target.closest('[data-filter-input]');
  if (inp && e.key === 'Enter') {
    e.preventDefault();
    if (inp.dataset.filterInput === 'keyword') ACTIONS['search-spaces']();
  }
});

/* ---------------------------- 登录 / 注册 交互 ---------------------------- */
$$('.auth-tab[data-authtab]').forEach((tab) => {
  tab.addEventListener('click', () => {
    $$('.auth-tab[data-authtab]').forEach((t) => t.classList.toggle('active', t === tab));
    const isLogin = tab.dataset.authtab === 'login';
    $('#loginForm').hidden = !isLogin;
    $('#registerForm').hidden = isLogin;
    (isLogin ? $('#loginUsername') : $('#regUsername')).focus();
  });
});

$$('[data-demo]').forEach((btn) => fillDemoBind(btn));
function fillDemoBind(btn) {
  btn.addEventListener('click', () => fillDemoAccount(btn.dataset.demo));
}
function fillDemoAccount(u) {
  $$('.auth-tab[data-authtab]').forEach((t) => t.classList.toggle('active', t.dataset.authtab === 'login'));
  $('#loginForm').hidden = false;
  $('#registerForm').hidden = true;
  $('#loginUsername').value = u;
  $('#loginPassword').value = '123456';
  $$('[data-demo]').forEach((b) => b.classList.toggle('active', b.dataset.demo === u));
  $('#loginPassword').focus();
}
window.fillDemoAccount = fillDemoAccount;

$$('[data-help]').forEach((btn) => {
  btn.addEventListener('click', () => showHelpModal());
});

$('#loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const username = $('#loginUsername').value.trim();
  const password = $('#loginPassword').value;
  if (!username || !password) return showNotice('请输入用户名和密码', 'warn');
  try {
    const d = await api('/api/login', { method: 'POST', body: { username, password } });
    showApp(d.user);
  } catch (err) { /* showNotice 已提示 */ }
});

$('#registerForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const payload = {
    username: $('#regUsername').value.trim(),
    real_name: $('#regRealName').value.trim(),
    phone: $('#regPhone').value.trim(),
    password: $('#regPassword').value,
  };
  if (payload.password !== $('#regPassword2').value) return showNotice('两次输入的密码不一致', 'warn');
  try {
    await api('/api/register', { method: 'POST', body: payload });
    showNotice('注册成功，请使用新账号登录');
    $$('.auth-tab[data-authtab]').forEach((t) => t.classList.toggle('active', t.dataset.authtab === 'login'));
    $('#loginForm').hidden = false;
    $('#registerForm').hidden = true;
    $('#loginUsername').value = payload.username;
    $('#loginPassword').value = '';
    $('#loginPassword').focus();
  } catch (err) { /* showNotice 已提示 */ }
});

$('#logoutBtn').addEventListener('click', async () => {
  try { await api('/api/logout', { method: 'POST', silent: true }); } catch (e) { /* ignore */ }
  clearTabSession();
  showLogin();
});

// Every tab owns its credential. Re-check only this tab's account and permissions.
window.addEventListener('focus', () => { if (state.user) synchronizeSession(true); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && state.user) synchronizeSession(true); });

/* ---------------------------- 自动刷新（30 秒） ---------------------------- */
setInterval(() => {
  if (!state.user || document.hidden) return;
  if (state.tab === 'recommend') { if (!$('#modalRoot').innerHTML) loadRecommendation().catch(() => {}); }
  else if (state.tab === 'spaces') refreshSpaces();
  else if (state.tab === 'dashboard') loadAdminDashboardSafe();
  else if (state.tab === 'admin-spaces') loadAdminSpaces().catch(() => {});
  else if (state.tab === 'parking') loadMyParking().catch(() => {});
  else if (state.tab === 'reservations') loadMyReservations().catch(() => {});
  else if ((state.tab === 'map' || state.tab === 'admin-map') && !state.map.placing && !$('#modalRoot').innerHTML) loadMap().catch(() => {});
}, 30000);
function loadAdminDashboardSafe() { loadDashboard().catch(() => {}); }

/* ---------------------------- 启动 ---------------------------- */
(async function boot() {
  if (PORTAL) {
    const admin = PORTAL === 'admin';
    document.title = 'ParkGo · ' + (admin ? '管理员端' : '车主端');
    $('.auth-head h2').textContent = admin ? '管理员登录' : '车主登录';
    $('.auth-head p').textContent = admin ? '管理车位、区域、账号与数据库' : '查看车位，完成预约、入场与结算';
    $('.auth-tab[data-authtab="register"]').hidden = admin;
    $$('[data-demo]').forEach(button => { button.hidden = (button.dataset.demo === 'admin') !== admin; });
    $('#otherPortalLink').href = admin ? '/owner/' : '/admin/';
    $('#otherPortalLink').textContent = admin ? '打开车主端 ↗' : '打开管理员端 ↗';
  }
  window.NAV = NAV;
  window.switchTab = switchTab;
  window.showHelpModal = showHelpModal;
  window.state = state;
  window.api = api;
  try {
    const d = PORTAL && tabSessionToken
      ? await api('/api/session/fork', { method: 'POST', silent: true })
      : await api('/api/me', { silent: true });
    showApp(d.user);
  } catch (e) {
    showLogin();
  }
})();
