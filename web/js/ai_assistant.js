/* AI 智能助手 · ParkGo 数字人（离线规则引擎 + 实时系统数据） */
'use strict';

(function () {
  const state = window.state || { user: null };
  const SUGGESTIONS = [
    '现在还有多少空闲车位？',
    '怎么预约车位？',
    '查看我的预约和停车',
    '15 分钟内收费吗？',
    '演示账号怎么登录？',
  ];
  const QUICK_LINKS = [
    { re: /智能推荐|推荐车位|一键预约|帮我推荐/, tab: 'recommend', label: '打开智能推荐' },
    { re: /车位总览|空闲|查看车位|找车位|详细车位/, tab: 'spaces', label: '前往车位总览' },
    { re: /我的预约|预约记录|取消预约|倒计时/, tab: 'reservations', label: '前往我的预约' },
    { re: /我的停车|离场|结算|计费|停放/, tab: 'parking', label: '前往我的停车' },
    { re: /我的车辆|绑定车辆|车牌/, tab: 'vehicles', label: '前往我的车辆' },
    { re: /数据概览|营收|使用率|统计/, tab: 'dashboard', label: '前往数据概览' },
    { re: /车位管理|新增车位|维护/, tab: 'admin-spaces', label: '前往车位管理' },
    { re: /区域管理|新增区域/, tab: 'admin-zones', label: '前往区域管理' },
    { re: /用户管理|重置密码|信用分/, tab: 'admin-users', label: '前往用户管理' },
    { re: /预约记录/, tab: 'admin-res', label: '前往预约记录' },
    { re: /停车记录/, tab: 'admin-rec', label: '前往停车记录' },
    { re: /操作日志|日志/, tab: 'admin-logs', label: '前往操作日志' },
    { re: /数据库对象|备份|权限|授权/, tab: 'admin-db', label: '前往数据库对象与权限' },
    { re: /个人资料|修改密码|手机号/, tab: 'profile', label: '前往个人资料' },
  ];

  function el(tag, cls, html) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  }

  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  const q = (sel, root = document) => root.querySelector(sel);

  /* 汽车人形态（擎天柱风格）：无圆形边框，红蓝重卡配色 + 车头胸甲 + 车灯眼 + 肩部车轮 */
  const AVATAR_SVG =
    '<svg viewBox="0 0 88 104" fill="none" xmlns="http://www.w3.org/2000/svg">' +
      '<defs>' +
        '<linearGradient id="aiRed" x1="20" y1="6" x2="66" y2="96" gradientUnits="userSpaceOnUse">' +
          '<stop stop-color="#F2554A"/><stop offset="1" stop-color="#B82420"/></linearGradient>' +
        '<linearGradient id="aiBlue" x1="20" y1="40" x2="68" y2="100" gradientUnits="userSpaceOnUse">' +
          '<stop stop-color="#2B7DDB"/><stop offset="1" stop-color="#124A96"/></linearGradient>' +
        '<linearGradient id="aiSilver" x1="32" y1="12" x2="56" y2="42" gradientUnits="userSpaceOnUse">' +
          '<stop stop-color="#F4F8FC"/><stop offset="1" stop-color="#C6D4E0"/></linearGradient>' +
        '<radialGradient id="aiGlow" cx="50%" cy="50%" r="50%">' +
          '<stop stop-color="#9BF7E0" stop-opacity=".9"/><stop offset="1" stop-color="#22C79B" stop-opacity="0"/></radialGradient>' +
      '</defs>' +

      /* 头顶尖角 */
      '<path d="M37 17L29 4L42 13" fill="url(#aiRed)" stroke="#7C1614" stroke-width="1.4" stroke-linejoin="round"/>' +
      '<path d="M51 17L59 4L46 13" fill="url(#aiRed)" stroke="#7C1614" stroke-width="1.4" stroke-linejoin="round"/>' +

      /* 肩甲与车轮 */
      '<path d="M14 62c0-9 7-16 16-17l14-4 14 4c9 1 16 8 16 17v17H14z" fill="url(#aiBlue)" stroke="#0E3B7A" stroke-width="1.6"/>' +
      '<circle cx="17" cy="74" r="10.5" fill="#1E2B38" stroke="#4D6173" stroke-width="2"/>' +
      '<circle cx="17" cy="74" r="5" fill="#8EA3B5"/><circle cx="17" cy="74" r="2" fill="#263848"/>' +
      '<circle cx="71" cy="74" r="10.5" fill="#1E2B38" stroke="#4D6173" stroke-width="2"/>' +
      '<circle cx="71" cy="74" r="5" fill="#8EA3B5"/><circle cx="71" cy="74" r="2" fill="#263848"/>' +
      '<path d="M16 54l10-8h8l-5 13zM72 54l-10-8h-8l5 13z" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.3"/>' +
      '<path d="M20 51h11M57 51h11" stroke="#F2C14E" stroke-width="2.2" stroke-linecap="round"/>' +

      /* 躯干：重卡前脸胸甲 + 格栅 + 车灯 */
      '<path d="M28 55h32l6 16v26H22V71z" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.6" stroke-linejoin="round"/>' +
      '<path d="M26 68h36v16H26z" fill="url(#aiBlue)" stroke="#0E3B7A" stroke-width="1.2"/>' +
      '<rect x="30" y="71" width="28" height="10" rx="2" fill="#1D2C3A"/>' +
      '<path d="M34 72v8M40 72v8M46 72v8M52 72v8" stroke="#7C93A6" stroke-width="1.5"/>' +
      '<rect x="23" y="65" width="7" height="5" rx="1.5" fill="#FFE9A3"/>' +
      '<rect x="58" y="65" width="7" height="5" rx="1.5" fill="#FFE9A3"/>' +
      '<circle cx="44" cy="94" r="4" fill="#8EF5D8" stroke="#0E8A6D" stroke-width="1.2"/>' +

      /* 手臂 */
      '<path d="M20 72l-7 14 5 4 8-12zM68 72l7 14-5 4-8-12z" fill="url(#aiBlue)" stroke="#0E3B7A" stroke-width="1.4"/>' +
      '<rect x="10" y="86" width="9" height="11" rx="3" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.2"/>' +
      '<rect x="69" y="86" width="9" height="11" rx="3" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.2"/>' +

      /* 颈部与头部 */
      '<rect x="39" y="39" width="10" height="7" rx="2" fill="#7A90A4"/>' +
      '<path d="M27 21c0-5 4-9 9-9h16c5 0 9 4 9 9v13c0 6-5 11-11 11H38c-6 0-11-5-11-11z" fill="url(#aiSilver)" stroke="#8CA3B5" stroke-width="1.5"/>' +
      /* 蓝色头盔与耳部天线 */
      '<path d="M27 22c0-6 4-10 10-10h14c6 0 10 4 10 10v4H27z" fill="url(#aiBlue)" stroke="#0E3B7A" stroke-width="1.4"/>' +
      '<rect x="22" y="24" width="6" height="10" rx="2.5" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.2"/>' +
      '<rect x="60" y="24" width="6" height="10" rx="2.5" fill="url(#aiRed)" stroke="#8E1C19" stroke-width="1.2"/>' +
      /* 面罩与 LED 车灯眼 */
      '<rect x="31" y="25" width="26" height="13" rx="4" fill="#12283C"/>' +
      '<ellipse cx="38" cy="31.5" rx="11" ry="7" fill="url(#aiGlow)" opacity=".45"/>' +
      '<ellipse cx="50" cy="31.5" rx="11" ry="7" fill="url(#aiGlow)" opacity=".45"/>' +
      '<path d="M33 30h9l3 3h-9zM55 30h-9l-3 3h9z" fill="#A6FBE4" class="ai-eye"/>' +
      /* 嘴部护栅 */
      '<rect x="35" y="40" width="18" height="4" rx="1.5" fill="#34495C"/>' +
      '<path d="M39 41v2M44 41v2M49 41v2" stroke="#A6BECE" stroke-width="1.2"/>' +
    '</svg>';

  const root = el('div', 'ai-assistant');
  root.innerHTML =
    '<div class="ai-panel" id="aiPanel" hidden>' +
      '<div class="ai-panel-head">' +
        '<div class="ai-avatar mini" aria-hidden="true">' + AVATAR_SVG + '</div>' +
        '<div class="ai-head-text"><h4>ParkGo 智能助手 <span class="ai-online">在线</span></h4>' +
          '<p>拖动头部可移动 · 车位查询与操作指引</p></div>' +
        '<button type="button" class="ai-close" id="aiClose" aria-label="收起助手">×</button>' +
      '</div>' +
      '<div class="ai-messages" id="aiMessages"></div>' +
      '<div class="ai-chips" id="aiChips"></div>' +
      '<div class="ai-input-row">' +
        '<input type="text" id="aiInput" placeholder="问我车位、预约、计费或操作…" maxlength="120" autocomplete="off">' +
        '<button type="button" class="ai-send" id="aiSend" aria-label="发送">➤</button>' +
      '</div>' +
    '</div>' +
    '<button type="button" class="ai-fab" id="aiFab" aria-label="拖动或点击打开小泊 AI 助手" title="拖动移动位置 · 单击向小泊提问">' +
      '<span class="ai-fab-ring"></span>' +
      '<span class="ai-avatar">' + AVATAR_SVG + '</span>' +
      '<span class="ai-fab-tip">拖动我 / 点击提问</span>' +
    '</button>';
  document.body.appendChild(root);

  const panel = q('#aiPanel', root);
  const messages = q('#aiMessages', root);
  const chips = q('#aiChips', root);
  const input = q('#aiInput', root);

  function bubble(role, html) {
    const item = el('div', 'ai-bubble ' + role);
    if (role === 'bot') {
      item.innerHTML = '<span class="ai-bot-avatar">' + AVATAR_SVG + '</span><div class="ai-bubble-text">' + html + '</div>';
    } else {
      item.innerHTML = '<div class="ai-bubble-text">' + esc(html) + '</div>';
    }
    messages.appendChild(item);
    messages.scrollTop = messages.scrollHeight;
    return item;
  }

  function typing() {
    const t = el('div', 'ai-bubble bot ai-typing');
    t.innerHTML = '<span class="ai-bot-avatar">' + AVATAR_SVG + '</span><div class="ai-bubble-text"><i></i><i></i><i></i></div>';
    messages.appendChild(t);
    messages.scrollTop = messages.scrollHeight;
    return t;
  }

  function addLink(label, tab) {
    return '<button type="button" class="ai-action" data-ai-tab="' + esc(tab) + '">' + esc(label) + ' →</button>';
  }

  function renderChips() {
    chips.innerHTML = SUGGESTIONS.map((s) => '<button type="button" class="ai-chip">' + esc(s) + '</button>').join('');
  }

  function open() {
    panel.hidden = false;
    root.classList.add('open');
    applyPos();
    if (!messages.children.length) {
      const u = state.user;
      const greet = u
        ? '你好，<b>' + esc(u.real_name) + '</b>！我是 ParkGo 智能助手。<br>可以帮你查实时车位、梳理操作步骤、解释计费与预约规则。'
        : '你好！我是 ParkGo 智能助手。<br>可以帮你了解系统功能、演示账号和停车流程。';
      bubble('bot', greet + '<div class="ai-quick">' +
        (u ? addLink('查看车位总览', 'spaces') + addLink('查看我的预约', 'reservations')
           : '<button type="button" class="ai-action" data-ai-demo="admin">填入管理员演示账号</button>') +
        '</div>');
      renderChips();
    }
    setTimeout(() => input.focus(), 60);
  }

  function close() {
    panel.hidden = true;
    root.classList.remove('open');
    applyPos();
  }

  async function deepseekAnswer(q, history) {
    if (window.state && window.state.user) {
      try {
        const d = await window.api('/api/ai/chat', {
          method: 'POST',
          silent: true,
          body: { message: q, history: history.slice(-8) },
        });
        if (d && d.reply) return esc(d.reply).replace(/\n/g, '<br>');
      } catch (e) { /* 降级到内置规则引擎 */ }
    }
    return null;
  }

  /* 离线知识库 + 实时系统数据（无需外部 API Key，断网可用） */
  async function answer(q) {
    const text = String(q || '').trim();
    if (!text) return '请输入你想问的问题。';
    const u = state.user;
    const isAdmin = u && u.role === 'admin';
    const allowed = (tab) => {
      const nav = (window.NAV && window.NAV[u ? u.role : 'owner']) || [];
      return nav.some((x) => x.key === tab);
    };
    const linkFor = (re) => {
      for (const item of QUICK_LINKS) {
        if (item.re.test(text) && allowed(item.tab)) return addLink(item.label, item.tab);
      }
      return '';
    };

    // 演示账号 / 登录
    if (/演示账号|怎么登录|账号密码|默认密码|忘记密码/.test(text)) {
      if (/忘记密码/.test(text)) {
        return '忘记密码有两种方式：<br>1. 在「个人资料」中凭原密码自行修改；<br>2. 请管理员在「用户管理」里把账号密码重置为 <code>123456</code>（会重新生成随机盐）。' +
          (allowed('profile') ? addLink('前往个人资料', 'profile') : '');
      }
      return '登录页提供了演示账号一键填入（密码均为 <code>123456</code>）：<br>' +
        '• <b>admin</b>：管理员，可维护区域/车位/用户并查看统计与备份<br>' +
        '• <b>user1 ~ user6</b>：车主，可预约、入场、结算<br>' +
        '也可以切换「注册车主」自行创建账号。' +
        (u ? '' : '<div class="ai-quick"><button type="button" class="ai-action" data-ai-demo="admin">填入管理员账号</button><button type="button" class="ai-action" data-ai-demo="user1">填入车主账号</button></div>');
    }

    // 实时车位 & 区域统计
    if (/空闲车位|剩余车位|车位状态|多少车位|车位情况|空位|没有车位|使用率|占用/.test(text)) {
      try {
        const d = await window.api('/api/summary', { silent: true });
        const t = d.total || {};
        const zones = (d.zones || []).map((z) =>
          '<li><b>' + esc(z.zone_name) + '</b>：空闲 ' + z.free_cnt + ' / 共 ' + z.total_cnt +
          '（已预约 ' + z.reserved_cnt + '，占用 ' + z.occupied_cnt + '，维护 ' + z.maintenance_cnt + '）</li>').join('');
        const freeNote = Number(t.free_cnt) > 0
          ? '目前还有 <b>' + t.free_cnt + '</b> 个空闲车位，可以直接预约或入场占用。'
          : '当前暂无空闲车位，可以看看是否有待使用的预约或稍后再试。';
        return '实时车位概况（' + esc(d.server_time || '') + '）：<br>' +
          '总车位 <b>' + t.total_cnt + '</b> · 空闲 <b style="color:#0e8a6d">' + t.free_cnt + '</b> · 已预约 ' +
          t.reserved_cnt + ' · 占用 ' + t.occupied_cnt + ' · 维护 ' + t.maintenance_cnt +
          '（空闲率 ' + t.free_rate + '%）。<br>' + freeNote +
          '<ul class="ai-list">' + zones + '</ul>' +
          (allowed('spaces') ? addLink('前往车位总览预约', 'spaces') : '');
      } catch (e) {
        return '暂时读取不到实时车位数据，请稍后再试。';
      }
    }

    // 我的预约 / 我的停车
    if (/我的预约|预约倒计时|我的停车|正在停|在停|我停/.test(text)) {
      if (!u) return '请先登录，我就能帮你查看本人的预约与在停车辆。';
      try {
        const [res, park] = await Promise.all([
          window.api('/api/reservations/my', { silent: true }),
          window.api('/api/parking/my', { silent: true }),
        ]);
        const rs = res.list || [];
        const active = (park.active || []);
        const pending = rs.filter((x) => x.status === 'pending');
        let html = '你的当前状态：<br>• 待使用预约 <b>' + pending.length + '</b> 条' + (pending.length ? '（' + pending.map((x) => esc(x.space_no) + ' 车位').join('、') + '）' : '') +
          '<br>• 在停车辆 <b>' + active.length + '</b> 辆' + (active.length ? '（' + active.map((x) => esc(x.space_no) + ' · ' + esc(maskPlate(x.plate_no))).join('、') + '）' : '');
        if (active.length && allowed('parking')) html += addLink('查看实时费用 / 离场结算', 'parking');
        if (pending.length && allowed('reservations')) html += addLink('凭预约入场或取消', 'reservations');
        return html;
      } catch (e) {
        return '读取个人数据时出错，请稍后重试。';
      }
    }

    // 计费规则
    if (/收费|计费|免费|多少钱|费用|价格|费率/.test(text)) {
      try {
        const d = await window.api('/api/zones', { silent: true });
        const zones = d.list || [];
        return '计费规则：<br>• <b>15 分钟内免费</b>，超过 15 分钟按小时向上取整；<br>' +
          '• 具体费率按车位所属区域/类型设置，以离场时数据库触发器计算结果为准。<br>' +
          (zones.length ? '当前区域：' + zones.map((z) => esc(z.zone_name)).join('、') + '。<br>' : '') +
          (allowed('spaces') ? addLink('在车位总览查看各车位费率', 'spaces') : '');
      } catch (e) { /* 忽略 */ }
      return '计费规则：<b>15 分钟内免费</b>，超出部分按小时向上取整，最终金额由离场触发器计算。';
    }

    // 智能推荐
    if (/智能推荐|推荐车位|推荐.*(车|停车)|一键预约|直接预约|帮我推荐/.test(text)) {
      if (!u) return '登录车主账号后即可使用「智能推荐」：系统会按车型匹配、历史偏好、实时余位与价格直接推荐车位并支持一键预约。';
      let tip = '';
      try {
        const d = await window.api('/api/recommendations', { silent: true });
        const rec = d.recommendation;
        if (rec) {
          tip = '<br>当前为你推荐：<b>' + esc(rec.zone_name) + ' · ' + esc(rec.space_no) + '</b>（综合匹配度 ' + Math.round(rec.score) + ' 分）' +
            '<br>理由：' + (rec.reasons || []).map((r) => esc(r.title) + '—' + esc(r.detail)).join('；');
        }
        if (d.pending) tip += '<br>你已有待使用预约 ' + esc(d.pending.space_no) + '，取消或入场后才会重新推荐。';
        else if ((d.active || []).length) tip += '<br>你当前有车辆正在停放，离场后才能预约。';
      } catch (e) { /* 仅作补充提示 */ }
      return '智能推荐：<br>• 登录后默认进入「智能推荐」，系统综合评分 100 分 = 车型与设施匹配 40 + 历史偏好 20 + 余位充足度 25 + 价格 15；<br>' +
        '• 新能源车优先推荐充电位，普通用户不会优先推荐无障碍/VIP 车位；<br>' +
        '• 直接点「一键预约」确认即可（所有新预约统一保留30分钟，须在30分钟内入场），不用先看车位列表；只有想自己挑时才点「查看详细车位」筛选区域/楼层。' +
        tip + (allowed('recommend') ? addLink('打开智能推荐', 'recommend') : '');
    }

    // 预约流程
    if (/怎么预约|如何预约|预约流程|预约车位|保留时长|超时|信用分/.test(text)) {
      if (/超时|信用分/.test(text)) {
        return '预约超时规则：<br>• 所有新预约统一保留 30 分钟，超时未入场由每分钟事件自动置为「已过期」并释放车位；<br>' +
          '• 每次超时未入场扣 <b>5 分信用分</b>（初始 100 分，范围 0~150）。' +
          (allowed('reservations') ? addLink('查看我的预约', 'reservations') : '');
      }
      return '智能推荐一键预约车位只需 3 步：<br>1. 先在「我的车辆」绑定车辆（最多 5 辆）；<br>' +
        '2. 在默认的「智能推荐」页确认系统推荐的车位（可切换车辆），点「一键预约」确认车辆即可（所有新预约统一保留30分钟，须在30分钟内入场）；也可到「车位总览」筛选绿色<b>空闲</b>车位点「预约」并选择车辆；<br>' +
        '3. 到「我的预约」点「立即入场占用」，须使用预约时绑定的同一辆车、同一车位。<br>' +
        '想自己挑选时，再点「查看详细车位」到「车位总览」筛选空闲车位预约或直接占用。' +
        (allowed('recommend') ? addLink('打开智能推荐', 'recommend') : '');
    }

    // 入场 / 离场
    if (/入场|占用|离场|结算|怎么停|怎么开走/.test(text)) {
      return '入场与离场：<br>• <b>凭预约入场</b>：在「我的预约」点「立即入场占用」，系统核对车辆与车位并核销预约单；<br>' +
        '• <b>临时停车</b>：在「车位总览」对空闲车位直接点「占用」；<br>' +
        '• <b>离场结算</b>：在「我的停车」点「离场结算」，触发器自动计算停车时长与费用、标记已支付并释放车位（15 分钟内免费）。' +
        (allowed('parking') ? addLink('前往我的停车', 'parking') : '');
    }

    // 车辆绑定
    if (/绑定车辆|添加车辆|车牌|我的车辆|最多几辆/.test(text)) {
      return '车辆管理：<br>• 在「我的车辆」点「＋ 绑定车辆」添加车牌、车辆类型与品牌，最多绑定 <b>5 辆</b>；<br>' +
        '• 车牌格式如 <code>鄂A12345</code>（燃油）、<code>鄂AD12345</code>（新能源），由数据库触发器校验；<br>' +
        '• 删除车辆走 <code>sp_delete_vehicle</code> 存储过程（应用账号本身无 DELETE 权限）。' +
        (allowed('vehicles') ? addLink('前往我的车辆', 'vehicles') : '');
    }

    // 校区地图
    if (/地图|校区|停车场位置|坐标|怎么走/.test(text)) {
      const mapTab = allowed('admin-map') ? 'admin-map' : allowed('map') ? 'map' : '';
      return '校区地图：<br>• 在「校区地图」查看鉴湖校区示意底图上的各停车场，标记颜色表示实时空闲率（绿=充足、黄=较少、橙=紧张、红=已满，B1 为地下车库）；<br>' +
        '• 点击地图标记可看该区实时车位与空闲车位号，点车位号直接预约；<br>' +
        (mapTab === 'admin-map'
          ? '• 管理员可在页面下方表格点「地图点选」直接在图上放位置，或「手动输入」经纬度，新增区域即可自动落点。'
          : '• 新增停车场由管理员填写经纬度（或地图点选）后自动出现在地图上。') +
        (mapTab ? addLink('打开校区地图', mapTab) : '');
    }

    // 管理员 / 数据库 / 备份
    if (/备份|恢复|mysqldump/.test(text)) {
      return '数据备份：<br>• 管理员可在「数据库对象与权限」点「立即备份数据库」，调用 <code>mysqldump</code> 导出到 <code>backup/backups</code>；<br>' +
        '• 命令行可执行 <code>.\\backup\\backup.ps1</code> 备份、<code>.\\backup\\restore.ps1</code> 恢复；<br>' +
        '• 系统已实测「备份 → 篡改 → 恢复 → 校验」全流程。' +
        (allowed('admin-db') ? addLink('前往数据库对象与权限', 'admin-db') : '');
    }
    if (/管理员|权限|授权|视图|存储过程|触发器|事件|并发|数据库/.test(text)) {
      return '管理端能力：<br>• <b>数据概览</b>：车位使用率、营收统计与在停车辆监控；<br>' +
        '• <b>区域 / 车位 / 用户管理</b>：维护基础数据、角色启停、信用分与密码重置；<br>' +
        '• <b>预约记录 / 停车记录 / 操作日志</b>：全量业务与审计数据；<br>' +
        '• <b>数据库对象与权限</b>：查看 7 表 / 7 视图 / 17 存储过程 / 12 触发器 / 1 事件与账号授权，支持一键备份。<br>' +
        '所有业务写操作都经存储过程 + 行锁/乐观锁保证并发安全。' +
        (isAdmin ? addLink('前往数据概览', 'dashboard') : '可用演示账号 <b>admin / 123456</b> 登录体验管理员端。');
    }

    // 个人资料 / 使用说明
    if (/个人资料|修改姓名|修改手机号|修改密码/.test(text)) {
      return '在「个人资料」可以修改本人真实姓名、手机号和登录密码（修改密码需验证原密码）。' +
        (allowed('profile') ? addLink('前往个人资料', 'profile') : '');
    }
    if (/使用说明|帮助|怎么用|功能|能做/.test(text)) {
      return 'ParkGo 支持：智能推荐一键预约、实时车位查看、校区地图找车场、车辆绑定、车位预约与取消、凭预约入场、临时占用、离场自动计费结算；' +
        '管理员还可维护区域/车位/用户与地图坐标、查看统计与日志、管理数据库权限与备份。<br>' +
        '可以在应用顶栏点「使用说明」查看完整操作指南，点右下角汽车人可随时提问。<br>' +
        '需要的话我可以直接带你操作：' + (state.user ? '<button type="button" class="ai-action" data-ai-help="1">查看使用说明 →</button>' : '') +
        (allowed('spaces') ? addLink('前往车位总览', 'spaces') : '');
    }

    const extra = linkFor(text);
    return '我可以帮你查询实时车位、解释预约与计费规则、指引操作步骤或介绍管理端功能。<br>' +
      '可以试试问：<b>「现在还有多少空闲车位？」</b>、<b>「怎么预约车位？」</b>、<b>「15 分钟内收费吗？」</b>。' + extra;
  }

  async function send(text) {
    const question = String(text || '').trim();
    if (!question) return;
    input.value = '';
    bubble('user', question);
    const t = typing();
    const history = Array.from(messages.querySelectorAll('.ai-bubble')).map((b) => ({
      role: b.classList.contains('user') ? 'user' : 'assistant',
      content: q('.ai-bubble-text', b).textContent.trim(),
    })).filter((x) => x.content).slice(0, -1);
    const reply = (await deepseekAnswer(question, history)) || (await answer(question));
    setTimeout(() => {
      t.remove();
      bubble('bot', reply);
    }, 180);
  }

  /* 可拖动：数字人悬浮球与对话窗口都可拖到任意位置，并记住位置 */
  let pos = null;
  try { pos = JSON.parse(localStorage.getItem('parkgo_ai_pos') || 'null'); } catch (e) { /* ignore */ }
  const SIZE = 96;
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function applyPos() {
    const vw = window.innerWidth, vh = window.innerHeight;
    if (!pos) { root.style.right = ''; root.style.bottom = ''; root.style.left = ''; root.style.top = ''; panel.classList.remove('below'); return; }
    const box = root.getBoundingClientRect();
    const pw = panel.hidden ? 0 : panel.offsetWidth;
    const ph = panel.hidden ? 0 : panel.offsetHeight;
    const minX = Math.max(6, pw - box.width + 6);
    const x = clamp(pos.x, minX, Math.max(minX, vw - box.width - 6));
    const y = clamp(pos.y, 6, Math.max(6, vh - box.height - 6));
    root.style.left = x + 'px';
    root.style.top = y + 'px';
    root.style.right = 'auto';
    root.style.bottom = 'auto';
    // 面板优先在悬浮球上方展开；空间不足时自动翻到下方
    panel.classList.toggle('below', !panel.hidden && y < ph + 115);
  }
  function savePos() {
    try { localStorage.setItem('parkgo_ai_pos', JSON.stringify(pos)); } catch (e) { /* ignore */ }
  }

  function dragSetup(handle, isPanel) {
    let dragging = false, moved = false, startX = 0, startY = 0, originX = 0, originY = 0;
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      if (isPanel && e.target.closest('button, a, input')) return;
      const b = root.getBoundingClientRect();
      pos = { x: b.left, y: b.top };
      startX = e.clientX; startY = e.clientY;
      originX = pos.x; originY = pos.y;
      dragging = true; moved = false;
      root.classList.add('dragging');
      try { handle.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      e.preventDefault();
    });
    handle.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX, dy = e.clientY - startY;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) moved = true;
      const wrap = root.getBoundingClientRect();
      pos.x = clamp(originX + dx, 6, Math.max(6, window.innerWidth - wrap.width - 6));
      pos.y = clamp(originY + dy, 6, Math.max(6, window.innerHeight - wrap.height - 6));
      applyPos();
    });
    const end = (e) => {
      if (!dragging) return;
      dragging = false;
      root.classList.remove('dragging');
      try { handle.releasePointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      if (moved) savePos();
      else if (!isPanel) panel.hidden ? open() : close();
      applyPos();
    };
    handle.addEventListener('pointerup', end);
    handle.addEventListener('pointercancel', end);
  }
  dragSetup(q('#aiFab', root), false);
  dragSetup(q('.ai-panel-head', root), true);
  window.addEventListener('resize', applyPos);
  applyPos();

  window.ParkGoAI = { open, close, send, isOpen: () => !panel.hidden, resetPosition: () => { pos = null; applyPos(); savePos(); } };
  q('#aiSend', root).addEventListener('click', () => send(input.value));
  q('#aiClose', root).addEventListener('click', (e) => {
    e.stopPropagation();
    close();
    applyPos();
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); send(input.value); }
  });
  chips.addEventListener('click', (e) => {
    const c = e.target.closest('.ai-chip');
    if (c) send(c.textContent);
  });
  messages.addEventListener('click', (e) => {
    const tabBtn = e.target.closest('[data-ai-tab]');
    if (tabBtn) {
      const tab = tabBtn.dataset.aiTab;
      if (typeof window.switchTab === 'function' && window.NAV && (window.NAV[window.state && window.state.user && window.state.user.role] || []).some((x) => x.key === tab)) {
        window.switchTab(tab);
        close();
        applyPos();
      }
      return;
    }
    const helpBtn = e.target.closest('[data-ai-help]');
    if (helpBtn) {
      if (typeof window.showHelpModal === 'function') {
        window.showHelpModal();
        close();
        applyPos();
      }
      return;
    }
    const demoBtn = e.target.closest('[data-ai-demo]');
    if (demoBtn && typeof window.fillDemoAccount === 'function') {
      window.fillDemoAccount(demoBtn.dataset.aiDemo);
      bubble('bot', '已为你填入 <b>' + esc(demoBtn.dataset.aiDemo) + ' / 123456</b>，点击「登录」即可进入。');
    }
  });

  if (typeof window.showApp === 'function') {
    const origShowApp = window.showApp;
    window.showApp = function (u) { const r = origShowApp.apply(this, arguments); root.classList.add('logged-in'); return r; };
  }
  if (typeof window.showLogin === 'function') {
    const origShowLogin = window.showLogin;
    window.showLogin = function () { const r = origShowLogin.apply(this, arguments); root.classList.remove('logged-in'); close(); return r; };
  }
  root.classList.toggle('logged-in', !!state.user);
})();
