'use strict';
/* AgentHub operations console. No external libraries or remote assets. */
(function () {
  // The application shell may be returned as HTML for missing static resources.
  fetch('/source/AgentHub-source.zip', { method: 'HEAD', cache: 'no-store' })
    .then(function (response) {
      if (response.ok && /^(application\/(zip|x-zip-compressed|octet-stream))\b/i.test(response.headers.get('content-type') || '')) {
        document.querySelectorAll('[data-source]').forEach(function (link) { link.hidden = false; });
      }
    }).catch(function () {});
  var API = '/api/v1';
  var SVGNS = 'http://www.w3.org/2000/svg';
  var TZ = 'Asia/Shanghai';
  var currentPage = '';
  var debounces = {};

  function $(id) { return document.getElementById(id); }
  function clear(node) { if (!node) return; while (node.firstChild) node.removeChild(node.firstChild); }
  function applyProps(el, props) {
    if (!props) return;
    Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') { el.className = v; }
      else if (k === 'text') { el.textContent = v; }
      else if (k.indexOf('on') === 0 && typeof v === 'function') { el.addEventListener(k.slice(2), v); }
      else if (v === true) { el.setAttribute(k, ''); }
      else { el.setAttribute(k, String(v)); }
    });
  }
  function appendKid(el, kid) {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) { kid.forEach(function (k) { appendKid(el, k); }); return; }
    if (kid.nodeType) { el.appendChild(kid); } else { el.appendChild(document.createTextNode(String(kid))); }
  }
  function h(tag, props) {
    var el = document.createElement(tag);
    applyProps(el, props);
    for (var i = 2; i < arguments.length; i++) appendKid(el, arguments[i]);
    return el;
  }
  function sv(tag, attrs, text) {
    var el = document.createElementNS(SVGNS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        el.setAttribute(k, String(v));
      });
    }
    if (text !== null && text !== undefined) el.textContent = String(text);
    return el;
  }
  function selectEl(options, value, props) {
    var el = h('select', props);
    options.forEach(function (o) {
      var v = String(o[0]);
      el.appendChild(h('option', { value: v, selected: v === String(value) }, o[1]));
    });
    el.value = String(value);
    return el;
  }
  function badge(text, tone) { return h('span', { class: 'badge ' + (tone || 'neutral') }, text); }
  function fmtNum(n) {
    if (n === null || n === undefined || n === '') return '—';
    var x = Number(n);
    if (!isFinite(x)) return '—';
    return x.toLocaleString('zh-CN');
  }
  function fmtBytes(n) {
    if (n === null || n === undefined) return '—';
    var x = Number(n);
    if (!isFinite(x)) return '—';
    if (x < 1024) return x + ' B';
    var units = ['KB', 'MB', 'GB', 'TB'];
    var u = -1;
    do { x = x / 1024; u++; } while (x >= 1024 && u < units.length - 1);
    return x.toFixed(x >= 100 ? 0 : x >= 10 ? 1 : 2).replace(/\.0+$/, '') + ' ' + units[u];
  }
  function fmtPct(ratio, digits) {
    if (ratio === null || ratio === undefined || ratio === '' || !isFinite(Number(ratio))) return '—';
    var d = digits === undefined ? 1 : digits;
    return (Number(ratio) * 100).toFixed(d).replace(/\.0+$/, '') + '%';
  }
  function toDate(v) {
    if (v === null || v === undefined || v === '') return null;
    var d;
    if (typeof v === 'number') { d = new Date(v * 1000); return isNaN(d.getTime()) ? null : d; }
    var s = String(v);
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) { d = new Date(s + 'T00:00:00+08:00'); return isNaN(d.getTime()) ? null : d; }
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(s)) s = s.replace(' ', 'T') + 'Z';
    d = new Date(s);
    return isNaN(d.getTime()) ? null : d;
  }
  function fmtDT(v, empty) {
    var d = toDate(v);
    if (!d) return empty === undefined ? '未知' : empty;
    try {
      return new Intl.DateTimeFormat('zh-CN', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(d).replace(/\//g, '-');
    } catch (e) { return d.toISOString().replace('T', ' ').slice(0, 19); }
  }
  function fmtEpoch(v, empty) {
    if (v === null || v === undefined || v === '') return empty === undefined ? '—' : empty;
    var d = new Date(Number(v) * 1000);
    if (isNaN(d.getTime())) return empty === undefined ? '—' : empty;
    return fmtDT(d);
  }
  function fmtAnyTime(v, empty) {
    if (v === null || v === undefined || v === '') return empty === undefined ? '未知' : empty;
    if (typeof v === 'number') return fmtEpoch(v, empty);
    return fmtDT(v, empty);
  }
  function dayLabel(day) { return String(day || '').slice(5, 10); }
  function beijingToday() { return new Date(Date.now() + 8 * 3600 * 1000).toISOString().slice(0, 10); }
  function shiftDay(day, delta) { var d = new Date(day + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + delta); return d.toISOString().slice(0, 10); }
  function shortTime(iso) { return fmtDT(iso, '未知'); }

  function loadingBox(label) {
    return h('div', { class: 'stateBox', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), h('strong', null, label || '正在加载…'));
  }
  function emptyBox(label) { return h('div', { class: 'stateBox' }, h('strong', null, label || '暂无数据')); }
  function errorBox(message, retry) {
    var box = h('div', { class: 'stateBox error', role: 'alert' }, h('strong', null, '加载失败'), h('span', null, message || '请稍后重试'));
    if (retry) box.appendChild(h('button', { type: 'button', class: 'btn small', onclick: retry }, '重试'));
    return box;
  }
  var toastTimer = null;
  function showToast(text, isError) {
    var el = $('notice');
    if (!el) return;
    el.textContent = text;
    el.className = 'notice show' + (isError ? ' error' : '');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.className = 'notice'; }, 3200);
  }
  function cancelDebounce(key) { if (debounces[key]) { clearTimeout(debounces[key]); debounces[key] = null; } }
  function scheduleLoad(key, fn, ms) { cancelDebounce(key); debounces[key] = setTimeout(function () { debounces[key] = null; fn(); }, ms === undefined ? 280 : ms); }
  function cancelAllDebounces() { Object.keys(debounces).forEach(cancelDebounce); }

  async function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', credentials: 'same-origin', headers: { 'Accept': 'application/json' } };
    if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    var res;
    try { res = await fetch(API + path, init); }
    catch (e) { throw new Error('无法连接后台服务，请检查网络或稍后重试'); }
    var data = null;
    var ct = res.headers.get('content-type') || '';
    if (ct.indexOf('json') !== -1) { try { data = await res.json(); } catch (e) { data = null; } }
    if (!res.ok) {
      var msg = data && data.detail;
      if (Array.isArray(msg)) msg = msg.map(function (x) { return (x && (x.msg || x.detail)) || ''; }).filter(Boolean).join('；');
      if (typeof msg !== 'string' || !msg) msg = '请求失败（HTTP ' + res.status + '）';
      var err = new Error(msg);
      err.status = res.status;
      err.factorRequired = res.headers.get('X-Factor-Required') === '1';
      if (res.status === 401 && path !== '/login' && path !== '/me') showLogin('会话已失效，请重新登录');
      throw err;
    }
    return data;
  }

  var PAGE_META = {
    dashboard: ['数据概览', '按北京时间自然日统计的真实运营指标。'],
    users: ['用户管理', '账号状态、注册与登录、资源占用。'],
    agents: ['助手管理', '运行状态、请求与异常摘要；暂停和恢复不会删除助手或更改令牌。'],
    tasks: ['任务管理', '按创建时间与状态查看任务；没有终态时间的任务显示为“—”。'],
    requests: ['请求日志', '智能体请求元数据、错误分类与慢请求；只读。'],
    groups: ['群聊管理', '群聊规模、成员与助手数量；冻结和解冻会写入操作审计。'],
    reports: ['举报中心','复核单条消息，向举报人反馈结果并记录违规警告。'],
    rules: ['敏感词管理','管理新消息的文本拦截规则。'],
    review: ['内容审核', '按账号、时间与类型审查私聊或用户与助手的消息；每次查询都记录审核原因。'],
    appeals: ['申诉复核', '查看用户申诉，填写复核回复并作出决定。'],
    audit: ['操作审计', '运营后台写操作的不可变记录，最新记录在前。'],
    security: ['安全中心', '用户登录事件、失败原因、会话与 Agent 请求异常。'],
    notifications: ['通知管理', '发布持久化的全员公告或指定用户通知；每次发布记录审计。'],
    storage: ['存储管理', '查看数据库与附件占用，管理账号共享配额。'],
    monitor: ['运维中心', '服务器资源、数据库与本地备份状态。'],
    settings: ['系统设置', '管理站点名称、Logo、维护模式、全站默认值及公告。']
  };
  var STATUS_LABELS = { scheduled:'待调度',waiting:'等待依赖',
    pending: '待领取', claimed: '已认领', running: '运行中', blocked: '已阻塞', need_approval: '待审批', done: '已完成', failed: '失败', cancelled: '已取消'
  };
  var STATUS_TONES = { scheduled:'info',waiting:'warn',pending: 'neutral', claimed: 'info', running: 'info', blocked: 'warn', need_approval: 'warn', done: 'ok', failed: 'danger', cancelled: 'neutral' };
  var AGENT_STATES = [
    ['all', '全部状态'], ['online', '在线'], ['delayed', '响应延迟'], ['manual', '手动状态'], ['offline', '离线'],
    ['never', '从未上线'], ['paused', '已暂停'], ['revoked', '已吊销'], ['archived', '已归档'], ['suspended', '账号已停用']
  ];
  var AGENT_TONES = { online: 'ok', delayed: 'warn', manual: 'info', offline: 'neutral', never: 'neutral', paused: 'warn', revoked: 'danger', archived: 'neutral', suspended: 'danger' };
  function agentStateLabel(s) { var m = { online: '在线', delayed: '响应延迟', manual: '手动状态', offline: '离线', never: '从未上线', paused: '已暂停', revoked: '已吊销', archived: '已归档', suspended: '账号已停用' }; return m[s] || s || '未知'; }
  function taskStatusLabel(s) { return STATUS_LABELS[s] || s || '未知'; }
  function appealStatusLabel(s) { var m = { pending: '待处理', approved: '已批准', rejected: '已驳回' }; return m[s] || s || '未知'; }
  function appealStatusTone(s) { return s === 'pending' ? 'warn' : s === 'approved' ? 'ok' : s === 'rejected' ? 'danger' : 'neutral'; }
  function loginReasonLabel(r) {
    var m = { invalid_credentials: '凭据错误', disabled: '账号已停用', rate_limited: '尝试过于频繁', unknown_account: '账号不存在' };
    return m[r] || r || '—';
  }
  function roleBadge(log) {
    if (!log) return badge('未知', 'neutral');
    if (log.kind === 'friend') return badge('私聊', 'info');
    if (log.kind === 'agent') return badge('助手会话', 'brand');
    return badge(String(log.kind || '未知'), 'neutral');
  }
  function resourceHint(u) {
    return '助手 ' + fmtNum(u.agents || 0) + '（归档 ' + fmtNum(u.agents_archived || 0) + '） · 任务 ' + fmtNum(u.tasks || 0) + ' · 消息 ' + fmtNum(u.messages || 0) + ' · 文件 ' + fmtNum(u.files || 0) + '（' + fmtBytes(u.file_bytes || 0) + '）';
  }
  function notesDetails(title, notes) {
    var items = [];
    if (Array.isArray(notes)) {
      notes.forEach(function (n) { if (n !== null && n !== undefined) items.push(typeof n === 'string' ? n : JSON.stringify(n)); });
    } else if (notes && typeof notes === 'object') {
      Object.keys(notes).forEach(function (k) {
        var v = notes[k];
        if (Array.isArray(v)) v.forEach(function (x) { items.push(String(x)); });
        else if (v !== null && v !== undefined) items.push(String(v));
      });
    }
    if (!items.length) return null;
    return h('details', { class: 'notes' }, h('summary', null, title || '口径与数据限制'), h('ul', { class: 'hintList' }, items.map(function (t) { return h('li', null, t); })));
  }
  function statCard(label, value, hint, tone) {
    return h('div', { class: 'statCard' + (tone ? ' ' + tone : '') }, h('p', { class: 'statLabel' }, label), h('div', { class: 'statValue' }, value), hint ? h('p', { class: 'statHint' }, hint) : null);
  }
  function statGrid(items) { return h('div', { class: 'statsGrid' }, items); }
  function cardHead(title, sub, tools) {
    return h('div', { class: 'cardHead' },
      h('div', null, h('h2', null, title), sub ? h('p', { class: 'cardSub' }, sub) : null),
      tools ? h('div', { class: 'cardTools' }, tools) : null);
  }
  function toolbarCount(node) { return h('p', { class: 'toolbarCount', 'aria-live': 'polite' }, node); }

  function renderPager(container, st, loader) {
    clear(container);
    if (!st || !st.data) return;
    var d = st.data;
    var page = Number(d.page || st.page || 1);
    var pages = Number(d.pages || 0);
    var total = Number(d.total || 0);
    var prev = h('button', { type: 'button', class: 'btn small', disabled: page <= 1, onclick: function () { if (page > 1) { st.page = page - 1; loader(); } } }, '上一页');
    var next = h('button', { type: 'button', class: 'btn small', disabled: page >= pages, onclick: function () { if (page < pages) { st.page = page + 1; loader(); } } }, '下一页');
    container.appendChild(h('div', { class: 'pager' },
      h('span', { class: 'pagerInfo' }, '第 ' + page + ' / ' + Math.max(1, pages) + ' 页 · 共 ' + fmtNum(total) + ' 条'),
      h('div', { class: 'pagerControls' }, prev, next)));
  }

  /* ------------------------------------------------------------ dashboard charts */
  function niceMax(value) {
    if (!isFinite(value) || value <= 0) return 1;
    var exp = Math.pow(10, Math.floor(Math.log10(value)));
    var f = value / exp;
    var nf = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
    return nf * exp;
  }
  function axisCount(value) {
    if (value >= 10000) { var w = value / 10000; return (Math.round(w * 10) / 10) + '万'; }
    return Math.round(value * 10) / 10;
  }
  function xAxisText(svg, items, slot, left, top, plotHeight, chartHeight) {
    var n = items.length;
    if (!n) return;
    var step = Math.max(1, Math.ceil(n / 7));
    var drawn = {};
    function add(i) {
      if (i < 0 || i >= n || drawn[i]) return;
      drawn[i] = true;
      svg.appendChild(sv('text', { x: (left + slot * (i + 0.5)).toFixed(1), y: chartHeight - 8, 'text-anchor': 'middle', class: 'axisText' }, dayLabel(items[i].day)));
    }
    for (var i = 0; i < n; i += step) add(i);
    add(n - 1);
  }
  function legendEl(series) {
    return h('div', { class: 'legend' }, series.map(function (s) { return h('span', null, h('i', { class: 'l' + s.legend }), s.label); }));
  }
  function barChartSvg(items, series, aria) {
    var W = 560, H = 220, L = 46, R = 12, T = 14, B = 30;
    var plotW = W - L - R, plotH = H - T - B;
    var max = 0;
    items.forEach(function (it) { series.forEach(function (s) { var v = Number(it[s.key]); if (isFinite(v) && v > max) max = v; }); });
    if (!items.length || max <= 0) return h('div', { class: 'chartEmpty' }, '所选周期内暂无记录');
    max = niceMax(max);
    var svg = sv('svg', { class: 'chart', viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': aria || '按日趋势图' });
    var g;
    for (g = 0; g <= 4; g++) {
      var y = T + plotH - plotH * g / 4;
      if (g > 0) svg.appendChild(sv('line', { x1: L, x2: W - R, y1: y.toFixed(1), y2: y.toFixed(1), class: 'gridLine' }));
      svg.appendChild(sv('text', { x: L - 8, y: (y + 3).toFixed(1), 'text-anchor': 'end', class: 'axisText' }, String(axisCount(max * g / 4))));
    }
    var n = items.length;
    var slot = plotW / n;
    var groupW = Math.max(2, Math.min(slot * 0.74, 72));
    var gap = series.length > 1 ? Math.min(2, groupW * 0.06) : 0;
    var barW = Math.max(1, (groupW - gap * (series.length - 1)) / series.length);
    items.forEach(function (it, i) {
      var base = L + slot * i + (slot - groupW) / 2;
      series.forEach(function (s, si) {
        var v = Number(it[s.key]); if (!isFinite(v)) v = 0;
        var bh = plotH * v / max;
        if (bh > 0) bh = Math.max(bh, 1);
        var rect = sv('rect', { x: (base + si * (barW + gap)).toFixed(2), y: (T + plotH - bh).toFixed(2), width: barW.toFixed(2), height: bh.toFixed(2), rx: Math.min(2, barW / 4).toFixed(2), class: s.cls });
        rect.appendChild(sv('title', null, String(it.day || '') + ' · ' + s.label + '：' + fmtNum(v)));
        svg.appendChild(rect);
      });
    });
    xAxisText(svg, items, slot, L, T, plotH, H);
    return svg;
  }
  function rateChartSvg(items, aria) {
    var W = 560, H = 220, L = 46, R = 12, T = 14, B = 30;
    var plotW = W - L - R, plotH = H - T - B;
    var n = items.length;
    var hasValue = items.some(function (it) { return it.success_rate !== null && it.success_rate !== undefined && isFinite(Number(it.success_rate)); });
    if (!n || !hasValue) return h('div', { class: 'chartEmpty' }, '所选周期暂无终态任务，成功率暂无可计算值');
    var svg = sv('svg', { class: 'chart', viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': aria || '任务成功率趋势' });
    for (var g = 0; g <= 4; g++) {
      var y = T + plotH * (1 - g / 4);
      if (g > 0) svg.appendChild(sv('line', { x1: L, x2: W - R, y1: y.toFixed(1), y2: y.toFixed(1), class: 'gridLine' }));
      svg.appendChild(sv('text', { x: L - 8, y: (y + 3).toFixed(1), 'text-anchor': 'end', class: 'axisText' }, (g * 25) + '%'));
    }
    var slot = plotW / n;
    var points = [], segments = [];
    items.forEach(function (it, i) {
      var v = it.success_rate;
      if (v === null || v === undefined || v === '' || !isFinite(Number(v))) { if (points.length) { segments.push(points); points = []; } return; }
      var rate = Math.max(0, Math.min(1, Number(v)));
      points.push({ x: L + slot * (i + 0.5), y: T + plotH * (1 - rate), it: it, rate: rate });
    });
    if (points.length) segments.push(points);
    segments.forEach(function (pts) {
      if (pts.length < 2) return;
      var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + p.x.toFixed(1) + ' ' + p.y.toFixed(1); }).join(' ');
      svg.appendChild(sv('path', { d: d, class: 'lineBrand' }));
    });
    segments.forEach(function (pts) {
      pts.forEach(function (p) {
        var c = sv('circle', { cx: p.x.toFixed(1), cy: p.y.toFixed(1), r: p.it.success_rate !== null ? 2.8 : 2.8, class: 'pointBrand' });
        c.appendChild(sv('title', null, String(p.it.day || '') + ' · 成功率 ' + fmtPct(p.rate, 1) + '（done ÷ (done+failed)）'));
        svg.appendChild(c);
      });
    });
    xAxisText(svg, items, slot, L, T, plotH, H);
    return svg;
  }
  function chartCard(title, meta, legend, body) {
    return h('div', { class: 'chartCard' },
      h('div', { class: 'chartTitleRow' }, h('h3', null, title), h('span', { class: 'chartMeta' }, meta || '')),
      legend || null, body);
  }

  /* ------------------------------------------------------------ dashboard page */
  var dashboardSt = { days: 7, data: null, seq: 0 };
  var dashEls = {};
  function mountDashboard() {
    var st = dashboardSt;
    dashboardSt.seq++;
    clear($('screen'));
    var daysSelect = selectEl([[7, '最近 7 天'], [14, '最近 14 天'], [30, '最近 30 天'], [90, '最近 90 天']], String(st.days), {
      id: 'dashDays', 'aria-label': '统计周期', onchange: function (e) { st.days = Number(e.target.value); loadDashboard(); }
    });
    var toolsCard = h('div', { class: 'card' },
      h('div', { class: 'filters', style: null },
        h('div', { class: 'field' }, h('label', { for: 'dashDays' }, '统计周期'), daysSelect),
        h('div', { class: 'field grow' }, h('span', null, '统计口径'), h('span', { class: 'small muted' }, '自然日按北京时间（UTC+8）00:00 分界；图表按日补零，今日截至生成时刻。'))));
    /* CSP forbids inline style attributes: remove any accidental attribute above. */
    toolsCard.querySelectorAll('[style]').forEach(function (n) { n.removeAttribute('style'); });
    dashEls = { body: h('div', { id: 'dashBody', class: 'screen' }, loadingBox('正在汇总运营数据…')) };
    $('screen').appendChild(toolsCard);
    $('screen').appendChild(dashEls.body);
    loadDashboard();
  }
  async function loadDashboard() {
    if (currentPage !== 'dashboard') return;
    var st = dashboardSt;
    var seq = ++st.seq;
    clear(dashEls.body);
    dashEls.body.appendChild(loadingBox('正在汇总运营数据…'));
    try {
      var d = await api('/admin/dashboard?days=' + encodeURIComponent(st.days));
      if (seq !== st.seq || currentPage !== 'dashboard') return;
      st.data = d;
      renderDashboard(d);
    } catch (e) {
      if (seq !== st.seq || currentPage !== 'dashboard') return;
      if (e.status === 401) return;
      clear(dashEls.body);
      dashEls.body.appendChild(errorBox(e.message, loadDashboard));
    }
  }
  function renderDashboard(d) {
    var body = dashEls.body;
    clear(body);
    var items = Array.isArray(d.items) ? d.items : [];
    var today = items.length ? items[items.length - 1] : {};
    function sum(key) { return items.reduce(function (acc, it) { var v = Number(it[key]); return acc + (isFinite(v) ? v : 0); }, 0); }
    var totalReg = sum('registrations'), totalActive = sum('active_users'), totalMsg = sum('messages'), totalTasks = sum('tasks');
    var done = sum('done_tasks'), failed = sum('failed_tasks'), totalReq = sum('requests'), reqErr = sum('request_errors');
    var totalLogins = sum('logins'), totalFailures = sum('login_failures');
    var overallRate = (done + failed) > 0 ? done / (done + failed) : null;
    var titleText = '所选周期（最近 ' + (d.days || items.length) + ' 天）';
    var partial = d.partial_today !== false;
    body.appendChild(h('div', { class: 'alertBanner' + (partial ? ' warn' : '') },
      h('div', null,
        h('strong', null, partial ? '今日数据不完整：' : '统计说明：'),
        ' 截至 ' + fmtAnyTime(d.generated_at, '未知') + '（北京时间），今日尚未结束，相关数字会继续变化。历史日界为北京时间 00:00。')));

    body.appendChild(h('h2', { class: 'eyebrow' }, '今日 · ' + (d.today || dayLabel(today.day) || '')));
    var todayTerminal = (Number(today.done_tasks) || 0) + (Number(today.failed_tasks) || 0);
    body.appendChild(statGrid([
      statCard('今日新增注册', fmtNum(today.registrations), '按账号创建时间（created_at）归入今日', 'brand'),
      statCard('今日活跃用户', fmtNum(today.active_users), '成功登录、发用户消息或创建任务的去重普通账号', 'info'),
      statCard('今日消息量', fmtNum(today.messages), '私聊 + 用户与助手对话 + 群聊，含助手消息', 'brand'),
      statCard('今日任务量', fmtNum(today.tasks), '已成功 ' + fmtNum(today.done_tasks) + ' · 已失败 ' + fmtNum(today.failed_tasks), 'info'),
      statCard('今日任务成功率', today.success_rate === null || today.success_rate === undefined ? '暂无' : fmtPct(today.success_rate, 1), 'done ÷ (done + failed) · 分母 ' + fmtNum(todayTerminal), today.success_rate === null || today.success_rate === undefined ? '' : 'ok'),
      statCard('今日登录', fmtNum(today.logins) + ' 成功 / ' + fmtNum(today.login_failures) + ' 失败', '登录事件自本版本上线后记录；注册不计入成功登录', (today.login_failures || 0) > 0 ? 'warn' : '')
    ]));

    body.appendChild(h('h2', { class: 'eyebrow' }, titleText));
    body.appendChild(statGrid([
      statCard('新增注册', fmtNum(totalReg), '按北京时间创建日合计', 'brand'),
      statCard('活跃用户（日合计）', fmtNum(totalActive), '每日去重后加总，非跨日唯一用户数', 'info'),
      statCard('消息总量', fmtNum(totalMsg), '三类消息写入条数合计', 'brand'),
      statCard('任务总量', fmtNum(totalTasks), '完成 ' + fmtNum(done) + ' · 失败 ' + fmtNum(failed) + '（按创建日归组）', 'info'),
      statCard('任务成功率', overallRate === null ? '暂无' : fmtPct(overallRate, 1), 'Σdone ÷ (Σdone + Σfailed)，不包含 cancelled 与未完成', overallRate === null ? '' : 'ok'),
      statCard('Agent 请求', fmtNum(totalReq) + ' 次 / ' + fmtNum(reqErr) + ' 异常', '异常：HTTP status ≥ 400 或 code 非 OK', reqErr > 0 ? 'warn' : '')
    ]));

    if (!items.length) {
      body.appendChild(emptyBox('所选周期暂无趋势数据'));
    } else {
      var grid = h('div', { class: 'chartsGrid' });
      var sReg = [{ key: 'registrations', label: '新增注册', cls: 'barBrand', legend: 'Brand' }];
      var sActive = [{ key: 'active_users', label: '活跃用户', cls: 'barInfo', legend: 'Info' }];
      var sMsg = [{ key: 'messages', label: '消息', cls: 'barBrand', legend: 'Brand' }];
      var sTask = [
        { key: 'tasks', label: '新建任务', cls: 'barInfo', legend: 'Info' },
        { key: 'done_tasks', label: '已完成', cls: 'barOk', legend: 'Ok' },
        { key: 'failed_tasks', label: '失败', cls: 'barDanger', legend: 'Danger' }
      ];
      grid.appendChild(chartCard('注册趋势', '合计 ' + fmtNum(totalReg) + ' · 按日补零', legendEl(sReg), barChartSvg(items, sReg, '按日新增注册趋势')));
      grid.appendChild(chartCard('活跃用户趋势', '日合计 ' + fmtNum(totalActive) + ' · 每日去重', legendEl(sActive), barChartSvg(items, sActive, '按日活跃用户趋势')));
      grid.appendChild(chartCard('消息量趋势', '合计 ' + fmtNum(totalMsg) + ' 条', legendEl(sMsg), barChartSvg(items, sMsg, '按日消息量趋势')));
      grid.appendChild(chartCard('任务量趋势', '新建 ' + fmtNum(totalTasks) + ' · 完成 ' + fmtNum(done) + ' · 失败 ' + fmtNum(failed), legendEl(sTask), barChartSvg(items, sTask, '按日任务量趋势')));
      var rateMeta = overallRate === null ? '暂无可计算值' : '所选周期 ' + fmtPct(overallRate, 1) + ' · done ÷ (done + failed)';
      grid.appendChild(chartCard('任务成功率趋势', rateMeta, legendEl([{ label: '成功率（按任务创建日归组）', legend: 'Brand' }]), rateChartSvg(items, '按日任务成功率趋势')));
      grid.appendChild(chartCard('登录成功 / 失败趋势', '成功 ' + fmtNum(totalLogins) + ' · 失败 ' + fmtNum(totalFailures), legendEl([{ key: 'logins', label: '成功登录', cls: 'barOk', legend: 'Ok' }, { key: 'login_failures', label: '失败登录', cls: 'barDanger', legend: 'Danger' }]), barChartSvg(items, [{ key: 'logins', label: '成功登录', cls: 'barOk', legend: 'Ok' }, { key: 'login_failures', label: '失败登录', cls: 'barDanger', legend: 'Danger' }], '按日登录成功与失败趋势')));
      body.appendChild(grid);
    }
    body.appendChild(notesDetails('看板指标口径与限制', d.notes));
  }

  /* ------------------------------------------------------------ shared helpers */
  function fieldEl(labelText, control, cls) {
    var props = {};
    if (control.id) props['for'] = control.id;
    return h('div', { class: 'field' + (cls ? ' ' + cls : '') }, h('label', props, labelText), control);
  }

  function queryString(params) {
    var pairs = [];
    Object.keys(params).forEach(function (k) {
      var v = params[k];
      if (v === null || v === undefined || v === '') return;
      pairs.push(encodeURIComponent(k) + '=' + encodeURIComponent(String(v)));
    });
    return pairs.length ? '?' + pairs.join('&') : '';
  }

  function miniStat(label, value, hint) {
    return h('div', { class: 'miniStat' }, h('strong', null, value), h('span', null, label), hint ? h('span', null, hint) : null);
  }

  function detailSection(id, title, hint, headers, rows, emptyText) {
    var block = h('div', { class: 'detailBlock', id: id || null },
      h('h3', null, h('span', null, title), hint ? h('small', null, hint) : null));
    if (!rows || !rows.length) {
      block.appendChild(h('p', { class: 'detailNote' }, emptyText || '暂无记录。'));
      return block;
    }
    var head = h('thead', null, h('tr', null, headers.map(function (x) { return h('th', null, x); })));
    var body = h('tbody');
    rows.forEach(function (cells) {
      body.appendChild(h('tr', null, cells.map(function (c) { return h('td', null, c); })));
    });
    block.appendChild(h('div', { class: 'tableWrap' }, h('table', { class: 'subTable' }, head, body)));
    return block;
  }

  /* ------------------------------------------------------------ action dialog */
  var pendingAction = null;
  function setActionBusy(busy) {
    var b = $('confirm'), c = $('cancel');
    if (b) b.disabled = !!busy;
    if (c) c.disabled = !!busy;
  }
  function openActionDialog(cfg) {
    var dlg = $('actionDialog');
    pendingAction = cfg;
    $('quotaField').hidden = !cfg.quota;
    if (cfg.quota) {
      var mode = $('quotaMode'), input = $('quotaValue'), cap = cfg.quota.quota_mib;
      mode.value = cap == null ? 'inherit' : cap === -1 ? 'unlimited' : 'limit';
      input.value = cap != null && cap >= 0 ? String(cap) : '';
      mode.onchange = function () { input.disabled = mode.value !== 'limit'; };
      mode.onchange();
    }
    $('actionTitle').textContent = cfg.title || '确认操作';
    $('actionText').textContent = cfg.text || '';
    $('actionReasonLabel').textContent = cfg.reasonLabel || '操作原因';
    $('ban').value = cfg.defaultReason || '';
    $('ban').placeholder = cfg.placeholder || '请填写操作原因';
    $('why').hidden = !cfg.needReason;
    $('actionError').textContent = '';
    $('confirm').className = 'btn ' + (cfg.tone === 'danger' ? 'danger' : 'primary');
    setActionBusy(false);
    if (!dlg.open) {
      if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
    }
    setTimeout(function () {
      if (!$('why').hidden) $('ban').focus(); else $('confirm').focus();
    }, 30);
  }
  function closeActionDialog() {
    var dlg = $('actionDialog');
    if (dlg.open) dlg.close();
    pendingAction = null;
  }
  function wireActionDialog() {
    var dlg = $('actionDialog'), form = $('actionForm');
    $('cancel').addEventListener('click', function () {
      if ($('confirm').disabled) return;
      closeActionDialog();
    });
    dlg.addEventListener('close', function () { pendingAction = null; setActionBusy(false); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      if (!pendingAction || $('confirm').disabled) return;
      var cfg = pendingAction;
      var why = $('ban').value.trim();
      if (cfg.needReason && !why) {
        $('actionError').textContent = '请填写操作原因';
        $('ban').focus();
        return;
      }
      if (why.length > 120) {
        $('actionError').textContent = '操作原因不能超过 120 个字符';
        return;
      }
      $('actionError').textContent = '';
      setActionBusy(true);
      Promise.resolve().then(function () { return cfg.run(why); }).then(function () {
        if (dlg.open) dlg.close();
        pendingAction = null;
        showToast(cfg.successText || '操作成功');
        if (typeof cfg.after === 'function') return cfg.after();
      }).catch(function (err) {
        $('actionError').textContent = (err && err.message) || '操作失败，请稍后重试';
        setActionBusy(false);
      });
    });
  }

  /* ------------------------------------------------------------ users */
  var usersSt = { q: '', status: 'all', login: 'all', sort: 'created', order: 'desc', page: 1, size: 15, data: null, seq: 0, detailSeq: 0, detailId: null };
  var usersEls = {};

  function usersLoading() {
    if (currentPage !== 'users' || !usersEls.results) return;
    clear(usersEls.results);
    usersEls.results.appendChild(loadingBox('正在筛选用户…'));
    clear(usersEls.pager);
    if (usersEls.count) usersEls.count.textContent = '';
  }

  function closeUserDetail() {
    usersSt.detailSeq++;
    usersSt.detailId = null;
    var host = $('userDetail');
    if (host) clear(host);
  }

  function refreshUsersAfter(uid) {
    if (currentPage !== 'users') return;
    loadUsers();
    if (usersSt.detailId === uid) openUserDetail(uid);
  }

  async function loadUsers() {
    if (currentPage !== 'users' || !usersEls.results) return;
    var st = usersSt, els = usersEls;
    var seq = ++st.seq;
    clear(els.results);
    els.results.appendChild(loadingBox('正在加载用户…'));
    clear(els.pager);
    if (els.count) els.count.textContent = '';
    try {
      var d = await api('/admin/paged/users' + queryString({
        q: st.q, status: st.status, login: st.login, sort: st.sort,
        order: st.order, page: st.page, size: st.size
      }));
      if (seq !== st.seq || currentPage !== 'users') return;
      st.data = d;
      st.page = Number(d.page) || 1;
      renderUsersList();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'users') return;
      if (err.status === 401) return;
      clear(els.results);
      els.results.appendChild(errorBox(err.message, function () { loadUsers(); }));
      clear(els.pager);
      if (els.count) els.count.textContent = '';
    }
  }

  function userRow(u) {
    var accountCell = h('td', null,
      h('div', { class: 'cellMain' }, u.name || u.id),
      h('span', { class: 'cellSub mono' }, u.id));
    var statusCell = h('td', null, u.disabled ? badge('已封禁', 'danger') : badge('正常', 'ok'));
    var createdCell = h('td', { class: 'nowrap' }, fmtDT(u.created_at, '未知'));
    var loginCell = h('td', { class: 'nowrap' }, u.last_login ? fmtDT(u.last_login, '未知') : (u.created_at ? '暂无记录' : '未知'));
    var usageCell = h('td', null, h('span', { class: 'small muted' }, resourceHint(u)));
    var actions = h('td', null, h('div', { class: 'rowActions' },
      h('button', { type: 'button', class: 'btn small ghost', onclick: function () { openUserDetail(u.id); } }, '详情'),
      u.disabled
        ? h('button', { type: 'button', class: 'btn small primary', onclick: function () { askUnbanUser(u); } }, '解封')
        : h('button', { type: 'button', class: 'btn small dangerSoft', onclick: function () { askBanUser(u); } }, '封号'),
      h('button', { type: 'button', class: 'btn small ghost', onclick: function () { askLogoutUser(u); } }, '注销会话')));
    return h('tr', null, accountCell, statusCell, createdCell, loginCell, usageCell, actions);
  }

  function renderUsersList() {
    var st = usersSt, els = usersEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) {
      tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '6' }, '没有符合条件的用户，请调整搜索或筛选条件。')));
    } else {
      items.forEach(function (u) { tbody.appendChild(userRow(u)); });
    }
    var table = h('table', null,
      h('thead', null, h('tr', null,
        h('th', null, '账号'), h('th', null, '状态'), h('th', null, '注册时间'),
        h('th', null, '最近登录'), h('th', null, '资源占用'), h('th', null, '操作'))),
      tbody);
    els.results.appendChild(h('div', { class: 'tableWrap' }, table));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 个账号' + (st.q ? ' · 当前搜索“' + st.q + '”' : '');
    renderPager(els.pager, st, function () { loadUsers(); });
  }

  function askBanUser(u) {
    openActionDialog({
      title: '确认封号',
      text: '将封禁账号 ' + (u.name || '') + '（' + u.id + '），并立即注销其全部用户会话。封号可随后解封。',
      reasonLabel: '封号原因', needReason: true, tone: 'danger',
      run: function (why) {
        return api('/admin/users/' + encodeURIComponent(u.id), { method: 'POST', body: { disabled: true, reason: why } });
      },
      successText: '账号已封禁，用户会话已注销',
      after: function () { refreshUsersAfter(u.id); }
    });
  }

  function askUnbanUser(u) {
    openActionDialog({
      title: '确认解封',
      text: '将恢复账号 ' + (u.name || '') + '（' + u.id + '）的登录。该操作会写入操作审计。',
      needReason: false, tone: 'primary',
      run: function () {
        return api('/admin/users/' + encodeURIComponent(u.id), { method: 'POST', body: { disabled: false, reason: '' } });
      },
      successText: '账号已解封',
      after: function () { refreshUsersAfter(u.id); }
    });
  }

  function askLogoutUser(u) {
    openActionDialog({
      title: '注销全部用户会话',
      text: '将立即注销 ' + (u.name || '') + '（' + u.id + '）的全部登录会话；不会修改账号状态或密码。',
      needReason: false, tone: 'danger',
      run: function () {
        return api('/admin/users/' + encodeURIComponent(u.id) + '/logout', { method: 'POST' });
      },
      successText: '用户会话已注销',
      after: function () { refreshUsersAfter(u.id); }
    });
  }

  function mountUsers() {
    currentPage = 'users'; usersSt.seq++;
    var st = usersSt;
    var screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'usersQ', type: 'search', value: st.q, placeholder: '账号 ID 或昵称', maxlength: '64', autocomplete: 'off' });
    var statusSel = selectEl([['all', '全部状态'], ['active', '正常'], ['disabled', '已封禁']], st.status, { id: 'usersStatus' });
    var loginSel = selectEl([['all', '全部登录时间'], ['7d', '最近 7 天登录'], ['30d', '最近 30 天登录'], ['never', '无登录记录']], st.login, { id: 'usersLogin' });
    var sortSel = selectEl([['created', '注册时间'], ['last_login', '最近登录'], ['id', '账号 ID'], ['name', '昵称']], st.sort, { id: 'usersSort' });
    var orderSel = selectEl([['desc', '降序'], ['asc', '升序']], st.order, { id: 'usersOrder' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'usersSize' });
    var form = h('form', { class: 'card filters tools', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索用户', qInput, 'grow'), fieldEl('账号状态', statusSel), fieldEl('登录时间', loginSel),
        fieldEl('排序', sortSel), fieldEl('顺序', orderSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: function () { resetUsersFilters(); } }, '重置'),
        h('button', { type: 'button', class: 'btn ghost', onclick: function () { openUserDetail(qInput.value.trim()); } }, '详情')));
    qInput.addEventListener('input', function () {
      st.q = qInput.value; st.page = 1;
      cancelDebounce('users');
      st.seq++; closeUserDetail(); usersLoading();
      scheduleLoad('users', loadUsers, 280);
    });
    statusSel.addEventListener('change', function () { st.status = statusSel.value; st.page = 1; closeUserDetail(); loadUsers(); });
    loginSel.addEventListener('change', function () { st.login = loginSel.value; st.page = 1; closeUserDetail(); loadUsers(); });
    sortSel.addEventListener('change', function () { st.sort = sortSel.value; st.page = 1; closeUserDetail(); loadUsers(); });
    orderSel.addEventListener('change', function () { st.order = orderSel.value; st.page = 1; closeUserDetail(); loadUsers(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; closeUserDetail(); loadUsers(); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      st.q = qInput.value.trim(); st.status = statusSel.value; st.login = loginSel.value;
      st.sort = sortSel.value; st.order = orderSel.value; st.size = Number(sizeSel.value); st.page = 1;
      cancelDebounce('users'); closeUserDetail(); loadUsers();
    });
    screen.appendChild(form);

    var resultsCard = h('section', { class: 'card' },
      cardHead('用户列表', '服务端分页与组合筛选 · 注册时间/最近登录为真实记录，迁移前缺失历史显示为未知'),
      h('div', { id: 'usersCount' }));
    var results = h('div', { id: 'usersResults' });
    var pager = h('div', { id: 'usersPager' });
    resultsCard.appendChild(h('p', { class: 'toolbarCount', id: 'usersCount' }));
    var countPlaceholder = resultsCard.querySelector('#usersCount');
    resultsCard.removeChild(countPlaceholder);
    var count = resultsCard.querySelector('#usersCount');
    resultsCard.appendChild(results);
    resultsCard.appendChild(pager);
    screen.appendChild(resultsCard);
    screen.appendChild(h('div', { id: 'userDetail', class: 'detailRegion' }));
    usersEls = { results: results, pager: pager, count: count };
    loadUsers();
  }

  function resetUsersFilters() {
    var st = usersSt;
    st.q = ''; st.status = 'all'; st.login = 'all'; st.sort = 'created'; st.order = 'desc'; st.size = 15; st.page = 1;
    cancelDebounce('users'); closeUserDetail();
    var q = $('usersQ'), status = $('usersStatus'), login = $('usersLogin'), sort = $('usersSort'), order = $('usersOrder'), size = $('usersSize');
    if (q) q.value = ''; if (status) status.value = 'all'; if (login) login.value = 'all';
    if (sort) sort.value = 'created'; if (order) order.value = 'desc'; if (size) size.value = '15';
    loadUsers();
  }

  async function openUserDetail(rawId) {
    var id = String(rawId || '').trim();
    if (currentPage !== 'users') return;
    if (!id) { showToast('请先输入完整账号 ID', true); return; }
    if (id.length > 64 || /[\u0000-\u001f]/.test(id)) { showToast('账号 ID 格式有误', true); return; }
    var st = usersSt;
    var host = $('userDetail');
    if (!host) return;
    var seq = ++st.detailSeq;
    st.detailId = id;
    clear(host);
    host.appendChild(loadingBox('正在加载用户详情…'));
    try {
      var d = await api('/admin/users/' + encodeURIComponent(id) + '/detail');
      if (seq !== st.detailSeq || st.detailId !== id || currentPage !== 'users') return;
      renderUserDetail(d);
    } catch (err) {
      if (seq !== st.detailSeq || st.detailId !== id || currentPage !== 'users') return;
      if (err.status === 401) return;
      clear(host);
      host.appendChild(errorBox(err.message, function () { openUserDetail(id); }));
    }
  }

  function renderUserDetail(d) {
    var host = $('userDetail');
    if (!host) return;
    var acc = d.account || {};
    var usage = d.usage || {};
    var stats = d.login_stats || {};
    var events = d.login_events || [];
    var sessions = d.sessions || [];
    var agents = d.agents || [];
    var tasks = d.tasks || [];
    var conversations = d.conversations || [];
    var appeals = d.appeals || [];
    var notifications = d.notifications || [];
    var adminEvents = d.events || [];
    var historical = !acc.created_at;
    var lastLogin = stats.last_login;
    var lastLoginValue = lastLogin ? fmtDT(lastLogin, '未知') : (historical ? '未知' : '暂无记录');
    var lastLoginHint = lastLogin ? '登录成功事件（不含注册）' : (historical ? '迁移前历史无法回填' : '当前仅记录上线后的登录事件');
    var successLogins = Number(stats.success_logins) || 0;
    var failedLogins = Number(stats.failed_logins) || 0;
    var agentsTotal = Number(usage.agents) || 0;
    var archivedAgents = Number(usage.agents_archived) || 0;
    var tasksTotal = Number(usage.tasks) || 0;
    var tasksDone = Number(usage.tasks_done) || 0;
    var messageTotal = Number(usage.messages);
    if (!isFinite(messageTotal)) messageTotal = (Number(usage.private_messages) || 0) + (Number(usage.agent_messages) || 0) + (Number(usage.group_messages) || 0);
    var files = Number(usage.files) || 0;
    var fileBytes = Number(usage.file_bytes) || 0;

    var head = h('div', { class: 'detailHead' },
      h('div', null,
        h('p', { class: 'eyebrow' }, 'USER PROFILE'),
        h('h2', null, acc.name || acc.id, ' ',
          h('span', { class: 'opsBadge' },
            acc.disabled ? badge('已封禁', 'danger') : badge('正常', 'ok'),
            badge(acc.allow_requests ? '允许好友申请' : '关闭好友申请', 'neutral'))),
        h('p', { class: 'cardSub' }, '账号 ', h('code', null, acc.id || '—'))),
      h('div', { class: 'btnGroup' },
        acc.disabled
          ? h('button', { type: 'button', class: 'btn small primary', onclick: function () { askUnbanUser(acc); } }, '解封')
          : h('button', { type: 'button', class: 'btn small dangerSoft', onclick: function () { askBanUser(acc); } }, '封号'),
        h('button', { type: 'button', class: 'btn small ghost', onclick: function () { askLogoutUser(acc); } }, '注销会话'),
        h('button', { type: 'button', class: 'btn small ghost', onclick: function () { closeUserDetail(); } }, '收起详情'),
        h('button', { type: 'button', class: 'btn small ghost', onclick: function () { openUserDetail(acc.id); } }, '刷新详情')));

    var section = h('section', { class: 'card detail', id: 'detail', 'aria-live': 'polite' }, head);
    if (historical) {
      section.appendChild(h('div', { class: 'alertBanner warn' },
        h('span', null, '历史限制：该账号创建于注册时间/登录事件采集上线前。注册时间、此前登录记录无法准确回填；下方的登录事件与成功/失败次数只覆盖上线后的真实记录。')));
    }
    section.appendChild(h('div', { class: 'detailGrid', style: null },
      miniStat('注册时间', acc.created_at ? fmtDT(acc.created_at) : '未知', historical ? '迁移前老账号，不伪造时间' : '账号创建时间'),
      miniStat('最近登录', lastLoginValue, lastLoginHint),
      miniStat('活跃会话', fmtNum(Number(d.sessions_active) || 0), '尚未过期的用户会话数'),
      miniStat('成功登录 / 失败', fmtNum(successLogins) + ' / ' + fmtNum(failedLogins), '成功次数不含注册事件'),
      miniStat('近 7 日失败登录', fmtNum(Number(stats.failures_7d) || 0), '用于识别异常尝试')));

    section.appendChild(h('div', { class: 'detailBlock' },
      h('h3', null, h('span', null, '资源占用'), h('small', null, '口径见页面下方说明')),
      h('div', { class: 'detailGrid' },
        miniStat('名下助手', fmtNum(agentsTotal), '其中归档 ' + fmtNum(archivedAgents) + ' 个'),
        miniStat('任务数', fmtNum(tasksTotal), '当前已完成 ' + fmtNum(tasksDone) + ' 个（不按日期截断）'),
        miniStat('消息数', fmtNum(messageTotal), '私聊 ' + fmtNum(Number(usage.private_messages) || 0) + ' · 助手 ' + fmtNum(Number(usage.agent_messages) || 0) + ' · 群聊 ' + fmtNum(Number(usage.group_messages) || 0)),
        miniStat('附件 / 存储', fmtNum(files) + ' 个', '附件字节合计 ' + fmtBytes(fileBytes) + '；不含数据库索引与消息文本'))));
    section.appendChild(h('p', { class: 'detailNote' },
      '资源口径：助手数包含归档助手（含所属的已归档/已吊销助手）；任务数为该用户创建的全部任务；消息数包含用户发出与助手发出的三类消息；存储只统计 chatfile.content 的字节大小（附件归属于上传者）。'));

    var taskRows = tasks.map(function (t) {
      return [h('span', { class: 'monoCell' }, t.id), h('span', { class: 'pre' }, t.title || '—'),
        badge(taskStatusLabel(t.status), (typeof STATUS_TONES !== 'undefined' ? STATUS_TONES[t.status] : 'neutral') || 'neutral'),
        fmtAnyTime(t.created_at, '—'), fmtEpoch(t.terminal_at, '—')];
    });
    section.appendChild(detailSection('userTasks', '最近任务', '最多展示最近 50 条 · 终态时间未知时显示 —',
      ['任务 ID', '标题', '状态', '创建时间', '进入终态时间'], taskRows, '该用户还没有任务。'));

    var agentRows = agents.map(function (a) {
      return [h('span', { class: 'monoCell' }, a.id), h('span', null, a.name || '—'),
        badge(agentStateLabel(a.state), AGENT_TONES[a.state] || 'neutral'),
        fmtAnyTime(a.last_seen, '从未'), h('span', { class: 'muted small' }, a.archived ? '已归档，不可暂停/恢复' : (a.paused ? '已暂停，可恢复' : '未暂停'))];
    });
    section.appendChild(detailSection('ownedAgents', '名下助手', '所有者：' + (acc.id || '—') + ' · 共 ' + fmtNum(agents.length) + ' 个',
      ['助手 ID', '名称', '运行状态', '最后请求', '暂停状态'], agentRows, '该用户还没有助手。'));

    var eventRows = events.map(function (e) {
      return [fmtDT(e.occurred_at, '未知'),
        e.success ? badge('成功', 'ok') : badge('失败', 'danger'),
        e.method === 'register' ? '注册（自动记录）' : (e.method === 'password' ? '密码登录' : (e.method || '—')),
        e.success ? '—' : loginReasonLabel(e.reason)];
    });
    section.appendChild(detailSection('loginEvents', '登录记录', '最近 30 条 · ' + (historical ? '历史未知，仅展示已采集事件' : '本次上线后采集'),
      ['发生时间', '结果', '方式', '失败原因'], eventRows,
      historical ? '历史未知：没有已采集的登录事件，且无法还原上线前的登录记录。' : '暂无登录事件记录。'));

    var sessionRows = sessions.map(function (s) {
      return [fmtAnyTime(s.created_at, '—'), fmtEpoch(s.expires, '—'), h('span', { class: 'monoCell' }, s.device || '—')];
    });
    section.appendChild(detailSection('userSessions', '当前活跃会话', '最多展示 20 条 · 仅未过期会话',
      ['会话创建时间', '过期时间', '设备 / 客户端'], sessionRows, '当前没有未过期的用户会话。'));

    var convRows = conversations.map(function (c) {
      return [roleBadge(c), fmtNum(Number(c.threads) || 0), fmtNum(Number(c.messages) || 0), fmtAnyTime(c.latest, '—')];
    });
    section.appendChild(detailSection('userConversations', '会话与消息摘要', '按类型汇总该用户参与的会话',
      ['类型', '对话方数量', '消息数', '最近消息'], convRows, '没有会话消息记录。'));

    var appealRows = appeals.map(function (a) {
      return [h('span', { class: 'monoCell' }, a.id), badge(appealStatusLabel(a.status), appealStatusTone(a.status)),
        h('div', { class: 'pre' }, a.body || '—'), fmtDT(a.created_at, '未知'),
        h('div', { class: 'pre' }, a.reply || '—'), fmtDT(a.decided_at, '—')];
    });
    section.appendChild(detailSection('userAppeals', '最近申诉', '最多展示 10 条',
      ['申诉 ID', '状态', '申诉内容', '提交时间', '复核回复', '处理时间'], appealRows, '该用户没有申诉记录。'));

    var noticeRows = notifications.map(function (n) {
      return [h('span', { class: 'monoCell' }, String(n.id)), h('span', { class: 'cellMain' }, n.title),
        h('div', { class: 'pre' }, n.body || ''), fmtDT(n.created_at, '未知')];
    });
    section.appendChild(detailSection('userNotifications', '最近通知', '最多展示 10 条 · 仅指定该用户的持久化通知',
      ['ID', '标题', '内容', '创建时间'], noticeRows, '该用户没有定向通知记录。'));

    var historyRows = adminEvents.map(function (e) {
      return [fmtDT(e.created_at, '未知'), e.actor || '—', h('span', { class: 'monoCell' }, e.action || '—')];
    });
    section.appendChild(detailSection('userAdminEvents', '相关操作审计', '最近 100 条 · 目标为该账号的后台写操作',
      ['时间', '操作人', '动作'], historyRows, '没有以该账号为目标的后台操作记录。'));
    clear(host);
    host.appendChild(section);
  }


  /* ------------------------------------------------------------ agent request log (read only) */
  var requestsSt = { agent_id: '', category: 'all', q: '', page: 1, size: 20, data: null, seq: 0 };
  var requestsEls = {};

  async function loadRequests() {
    if (currentPage !== 'requests' || !requestsEls.results) return;
    var st = requestsSt, seq = ++st.seq;
    clear(requestsEls.results); requestsEls.results.appendChild(loadingBox('正在加载请求日志…'));
    clear(requestsEls.pager);
    try {
      var d = await api('/admin/paged/requests' + queryString({
        agent_id: st.agent_id, category: st.category, q: st.q, page: st.page, size: st.size
      }));
      if (seq !== st.seq || currentPage !== 'requests') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderRequests();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'requests') return;
      if (err.status === 401) return;
      clear(requestsEls.results); requestsEls.results.appendChild(errorBox(err.message, loadRequests));
      clear(requestsEls.pager);
    }
  }

  function requestRow(r) {
    var code = Number(r.status) || 0;
    var tone = code >= 500 ? 'danger' : (code >= 400 ? 'warn' : 'ok');
    var duration = Number(r.duration_ms);
    return h('tr', null,
      h('td', { class: 'monoCell' }, String(r.id)),
      h('td', { class: 'nowrap' }, fmtEpoch(r.created_at, '—')),
      h('td', null, r.agent_id ? h('span', { class: 'monoCell' }, r.agent_id) : badge('未关联助手', 'neutral')),
      h('td', null, h('div', { class: 'cellMain' }, h('span', { class: 'monoCell' }, r.method || '—'), ' ', h('span', { class: 'monoCell' }, r.route || '—')),
        h('span', { class: 'cellSub' }, r.code || '—')),
      h('td', null, badge(String(r.status) || '—', tone)),
      h('td', { class: 'nowrap' }, isFinite(duration) ? h('span', { class: duration >= 1000 ? 'dangerText' : '' }, duration + ' ms') : '—'));
  }

  function renderRequests() {
    var st = requestsSt, els = requestsEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) {
      tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '6' }, st.agent_id ? '该助手在所选条件下没有请求记录（仅保留服务端记录的元数据）。' : '没有符合条件的请求记录。')));
    } else {
      items.forEach(function (r) { tbody.appendChild(requestRow(r)); });
    }
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'ID'), h('th', null, '时间（北京时间）'), h('th', null, '助手'),
        h('th', null, '方法与路由 / 业务码'), h('th', null, 'HTTP 状态'), h('th', null, '耗时'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 条请求' + (st.agent_id ? ' · 助手 ' + st.agent_id : '');
    renderPager(els.pager, st, loadRequests);
  }

  function resetRequestsFilters() {
    var st = requestsSt;
    st.agent_id = ''; st.category = 'all'; st.q = ''; st.page = 1; st.size = 20;
    cancelDebounce('requests'); loadRequests();
  }

  function mountRequests() {
    currentPage = 'requests'; requestsSt.seq++;
    var st = requestsSt, screen = $('screen'); clear(screen);
    var agentInput = h('input', { id: 'requestsAgent', type: 'search', value: st.agent_id, placeholder: '完整助手 ID', maxlength: '64', autocomplete: 'off' });
    var catSel = selectEl([['all', '全部类别'], ['401', '401 未认证'], ['unassigned', '401 且未关联助手'], ['4xx', '其他 4xx'], ['5xx', '5xx 服务端错误'], ['slow', '慢请求（≥1000ms）']], st.category, { id: 'requestsCategory' });
    var qInput = h('input', { id: 'requestsQ', type: 'search', value: st.q, placeholder: '方法、业务码或路由', maxlength: '64', autocomplete: 'off' });
    var sizeSel = selectEl([['10', '10 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条'], ['100', '100 条']], String(st.size), { id: 'requestsSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('助手 ID', agentInput), fieldEl('异常类别', catSel), fieldEl('搜索', qInput, 'grow'), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetRequestsFilters }, '重置')));
    agentInput.addEventListener('input', function () { st.agent_id = agentInput.value.trim(); st.page = 1; cancelDebounce('requests'); scheduleLoad('requests', loadRequests, 300); });
    catSel.addEventListener('change', function () { st.category = catSel.value; st.page = 1; loadRequests(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadRequests(); });
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('requests'); scheduleLoad('requests', loadRequests, 300); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      st.agent_id = agentInput.value.trim(); st.category = catSel.value; st.q = qInput.value.trim(); st.size = Number(sizeSel.value); st.page = 1;
      cancelDebounce('requests'); loadRequests();
    });
    screen.appendChild(form);
    var results = h('div', { id: 'requestsResults' });
    var pager = h('div', { id: 'requestsPager' });
    var count = h('p', { class: 'toolbarCount', id: 'requestsCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('请求日志', '只读 · 数据来自 ops_requests 视图；路由与业务码已脱敏归类，不包含 token、请求体或响应体'),
      count, results, pager));
    requestsEls = { results: results, pager: pager, count: count };
    loadRequests();
  }

  /* ------------------------------------------------------------ agents */
  var agentsSt = { q: '', state: 'all', owner: '', sort: 'last_seen', order: 'desc', page: 1, size: 15, data: null, seq: 0 };
  var agentsEls = {};

  async function loadAgents() {
    if (currentPage !== 'agents' || !agentsEls.results) return;
    var st = agentsSt, seq = ++st.seq;
    clear(agentsEls.results); agentsEls.results.appendChild(loadingBox('正在加载助手…'));
    clear(agentsEls.pager);
    try {
      var d = await api('/admin/paged/agents' + queryString({
        q: st.q, state: st.state, owner: st.owner, sort: st.sort, order: st.order, page: st.page, size: st.size
      }));
      if (seq !== st.seq || currentPage !== 'agents') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderAgents();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'agents') return;
      if (err.status === 401) return;
      clear(agentsEls.results); agentsEls.results.appendChild(errorBox(err.message, loadAgents));
      clear(agentsEls.pager);
    }
  }

  function agentRow(a) {
    var stateCell = h('td', null,
      badge(agentStateLabel(a.state), AGENT_TONES[a.state] || 'neutral'),
      h('span', { class: 'cellSub' }, a.active ? '凭据已配置' : '凭据已吊销 / 未配置'));
    var ownerCell = h('td', null,
      h('div', { class: 'cellMain' }, a.owner_name || a.owner),
      h('span', { class: 'cellSub mono' }, a.owner));
    var actions = h('td', null, h('div', { class: 'rowActions' },
      a.archived
        ? h('span', { class: 'small muted' }, '已归档，不可暂停/恢复')
        : (a.paused
          ? h('button', { type: 'button', class: 'btn small primary', onclick: function () { askResumeAgent(a); } }, '恢复')
          : h('button', { type: 'button', class: 'btn small warnSoft', onclick: function () { askPauseAgent(a); } }, '暂停')),
      h('button', { type: 'button', class: 'btn small ghost', onclick: function () {
        requestsSt.agent_id = a.id; requestsSt.category = 'all'; requestsSt.q = ''; requestsSt.page = 1;
        goToPage('requests');
      } }, '请求日志')));
    return h('tr', null,
      h('td', null, h('div', { class: 'cellMain' }, a.name || '—'), h('span', { class: 'cellSub mono' }, a.id)),
      ownerCell,
      h('td', { class: 'nowrap' }, fmtAnyTime(a.last_seen, '从未请求')),
      stateCell,
      h('td', null, h('div', { class: 'cellMain' }, fmtNum(a.requests_24h || 0) + ' 次'), h('span', { class: 'cellSub' }, '近 24 小时')),
      h('td', null, (a.errors_24h || 0) > 0 ? h('span', { class: 'dangerText' }, fmtNum(a.errors_24h) + ' 次') : '0 次'),
      actions);
  }

  function renderAgents() {
    var st = agentsSt, els = agentsEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '7' }, '没有符合条件的助手。')));
    else items.forEach(function (a) { tbody.appendChild(agentRow(a)); });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, '助手'), h('th', null, '所有者'), h('th', null, '最后请求'),
        h('th', null, '运行状态'), h('th', null, '请求量'), h('th', null, '异常'), h('th', null, '操作'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 个助手 · 请求/异常为近 24 小时（滚动窗口）';
    renderPager(els.pager, st, loadAgents);
  }

  function agentActionText(a, resume) {
    return resume
      ? '将恢复助手 ' + (a.name || '') + '（' + a.id + '）为可轮询状态（paused=false）。不修改或返回 token，不删除任务与历史记录。'
      : '将暂停助手 ' + (a.name || '') + '（' + a.id + '）的轮询（paused=true）。这是可逆操作：暂停期间客户端请求会被拒绝（AGENT_PAUSED），不会删除助手、凭据、任务或历史消息。';
  }
  function askPauseAgent(a) {
    openActionDialog({
      title: '暂停助手', text: agentActionText(a, false), reasonLabel: '暂停原因', needReason: true, tone: 'danger',
      successText: '助手已暂停',
      run: function (why) { return api('/admin/agents/' + encodeURIComponent(a.id) + '/pause', { method: 'POST', body: { reason: why } }); },
      after: function () { if (currentPage === 'agents') loadAgents(); }
    });
  }
  function askResumeAgent(a) {
    openActionDialog({
      title: '恢复助手', text: agentActionText(a, true), reasonLabel: '恢复原因', needReason: true, tone: 'primary',
      successText: '助手已恢复',
      run: function (why) { return api('/admin/agents/' + encodeURIComponent(a.id) + '/resume', { method: 'POST', body: { reason: why } }); },
      after: function () { if (currentPage === 'agents') loadAgents(); }
    });
  }

  function refreshAgentsNow() {
    if (currentPage !== 'agents') return;
    agentsSt.q = $('agentsQ').value.trim(); agentsSt.owner = $('agentsOwner').value.trim();
    agentsSt.state = $('agentsState').value; agentsSt.sort = $('agentsSort').value; agentsSt.order = $('agentsOrder').value;
    agentsSt.size = Number($('agentsSize').value); agentsSt.page = 1; loadAgents();
  }
  function resetAgentsFilters() {
    var st = agentsSt; st.q = ''; st.owner = ''; st.state = 'all'; st.sort = 'last_seen'; st.order = 'desc'; st.size = 15; st.page = 1;
    if ($('agentsQ')) $('agentsQ').value = ''; if ($('agentsOwner')) $('agentsOwner').value = '';
    if ($('agentsState')) $('agentsState').value = 'all'; if ($('agentsSort')) $('agentsSort').value = 'last_seen';
    if ($('agentsOrder')) $('agentsOrder').value = 'desc'; if ($('agentsSize')) $('agentsSize').value = '15';
    loadAgents();
  }

  function mountAgents() {
    currentPage = 'agents'; agentsSt.seq++;
    var st = agentsSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'agentsQ', type: 'search', value: st.q, placeholder: '助手 ID、名称、所有者', maxlength: '64', autocomplete: 'off' });
    var stateSel = selectEl(AGENT_STATES, st.state, { id: 'agentsState' });
    var ownerInput = h('input', { id: 'agentsOwner', type: 'search', value: st.owner, placeholder: '所有者账号 ID', maxlength: '32', autocomplete: 'off' });
    var sortSel = selectEl([['last_seen', '最后请求时间'], ['id', '助手 ID'], ['name', '名称'], ['requests', '近 24h 请求量'], ['errors', '近 24h 异常']], st.sort, { id: 'agentsSort' });
    var orderSel = selectEl([['desc', '降序'], ['asc', '升序']], st.order, { id: 'agentsOrder' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'agentsSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索助手', qInput, 'grow'), fieldEl('运行状态', stateSel), fieldEl('所有者账号', ownerInput),
        fieldEl('排序', sortSel), fieldEl('顺序', orderSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetAgentsFilters }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('agents'); scheduleLoad('agents', loadAgents, 300); });
    ownerInput.addEventListener('input', function () { st.owner = ownerInput.value.trim(); st.page = 1; cancelDebounce('agents'); scheduleLoad('agents', loadAgents, 300); });
    stateSel.addEventListener('change', function () { st.state = stateSel.value; st.page = 1; loadAgents(); });
    sortSel.addEventListener('change', function () { st.sort = sortSel.value; st.page = 1; loadAgents(); });
    orderSel.addEventListener('change', function () { st.order = orderSel.value; st.page = 1; loadAgents(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadAgents(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('agents'); refreshAgentsNow(); });
    screen.appendChild(form);
    var results = h('div', { id: 'agentsResults' });
    var pager = h('div', { id: 'agentsPager' });
    var count = h('p', { class: 'toolbarCount', id: 'agentsCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('助手列表', '运行状态只读计算 · 可逆暂停/恢复写入审计 · 不读取或返回 token 明文'),
      count, results, pager,
      h('p', { class: 'detailNote' }, '状态口径：在线/延迟依据 last_seen 与 poll_seconds 的 2 秒 / 4 秒窗口；已归档、账号停用、已吊销、已暂停优先判定；从未上线为 last_seen 为空；“凭据已配置”仅表示 token_hash 非空，不代表当前在线。异常 = 近 24h 内 HTTP 状态 ≥400 或业务码非 OK；含 401 未认证请求。')));
    agentsEls = { results: results, pager: pager, count: count };
    loadAgents();
  }


  /* ------------------------------------------------------------ tasks */
  var tasksSt = { q: '', status: 'all', owner: '', agent_id: '', sort: 'created', order: 'desc', page: 1, size: 15, data: null, seq: 0 };
  var tasksEls = {};

  async function loadTasks() {
    if (currentPage !== 'tasks' || !tasksEls.results) return;
    var st = tasksSt, seq = ++st.seq;
    clear(tasksEls.results); tasksEls.results.appendChild(loadingBox('正在加载任务…'));
    clear(tasksEls.pager);
    try {
      var d = await api('/admin/paged/tasks' + queryString({
        q: st.q, status: st.status, owner: st.owner, agent_id: st.agent_id, sort: st.sort, order: st.order, page: st.page, size: st.size
      }));
      if (seq !== st.seq || currentPage !== 'tasks') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderTasks();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'tasks') return;
      if (err.status === 401) return;
      clear(tasksEls.results); tasksEls.results.appendChild(errorBox(err.message, loadTasks));
      clear(tasksEls.pager);
    }
  }

  function taskRow(t) {
    return h('tr', null,
      h('td', null, h('span', { class: 'monoCell' }, t.id), h('span', { class: 'cellSub' }, t.title || '（无标题）')),
      h('td', null, h('div', { class: 'cellMain' }, t.owner_name || t.owner || '—'), h('span', { class: 'cellSub mono' }, t.owner || '—')),
      h('td', null, h('div', { class: 'cellMain' }, t.agent_name || '—'), h('span', { class: 'cellSub mono' }, t.agent_id || '—')),
      h('td', null, badge(taskStatusLabel(t.status), STATUS_TONES[t.status] || 'neutral')),
      h('td', { class: 'nowrap' }, fmtAnyTime(t.created_at, '—')),
      h('td', { class: 'nowrap' }, t.terminal_at ? fmtEpoch(t.terminal_at, '未知') : h('span', { class: 'muted' }, '未知 / 未终态')),
      h('td', null, h('div', { class: 'cellMain' }, '尝试 ' + fmtNum(t.attempts || 0) + ' 次'),
        h('span', { class: 'cellSub' }, '截止 ' + fmtAnyTime(t.deadline, '—') + ' · 优先级 ' + fmtNum(t.priority || 0))));
  }

  function renderTasks() {
    var st = tasksSt, els = tasksEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '7' }, '没有符合条件的任务。')));
    else items.forEach(function (t) { tbody.appendChild(taskRow(t)); });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, '任务'), h('th', null, '所有者'), h('th', null, '助手'), h('th', null, '状态'),
        h('th', null, '创建时间'), h('th', null, '进入终态时间'), h('th', null, '尝试 / 截止'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 个任务';
    renderPager(els.pager, st, loadTasks);
  }

  function refreshTasksNow() {
    if (currentPage !== 'tasks') return;
    var st = tasksSt;
    st.q = $('tasksQ').value.trim(); st.status = $('tasksStatus').value; st.owner = $('tasksOwner').value.trim();
    st.agent_id = $('tasksAgent').value.trim(); st.sort = $('tasksSort').value; st.order = $('tasksOrder').value;
    st.size = Number($('tasksSize').value); st.page = 1; loadTasks();
  }
  function resetTasksFilters() {
    var st = tasksSt; st.q = ''; st.status = 'all'; st.owner = ''; st.agent_id = ''; st.sort = 'created'; st.order = 'desc'; st.size = 15; st.page = 1;
    ['tasksQ', 'tasksOwner', 'tasksAgent'].forEach(function (id) { if ($(id)) $(id).value = ''; });
    if ($('tasksStatus')) $('tasksStatus').value = 'all'; if ($('tasksSort')) $('tasksSort').value = 'created';
    if ($('tasksOrder')) $('tasksOrder').value = 'desc'; if ($('tasksSize')) $('tasksSize').value = '15';
    loadTasks();
  }

  function mountTasks() {
    currentPage = 'tasks'; tasksSt.seq++;
    var st = tasksSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'tasksQ', type: 'search', value: st.q, placeholder: '任务 ID、标题、所有者、助手', maxlength: '64', autocomplete: 'off' });
    var statusSel = selectEl([['all', '全部状态'], ['scheduled','待调度'], ['waiting','等待依赖'], ['pending', '待处理'], ['claimed', '已认领'], ['running', '运行中'], ['blocked', '已阻塞'], ['need_approval', '待审批'], ['done', '已完成'], ['failed', '失败'], ['cancelled', '已取消']], st.status, { id: 'tasksStatus' });
    var ownerInput = h('input', { id: 'tasksOwner', type: 'search', value: st.owner, placeholder: '所有者账号 ID', maxlength: '32', autocomplete: 'off' });
    var agentInput = h('input', { id: 'tasksAgent', type: 'search', value: st.agent_id, placeholder: '助手 ID', maxlength: '64', autocomplete: 'off' });
    var sortSel = selectEl([['created', '创建时间'], ['id', '任务 ID'], ['status', '状态'], ['attempts', '尝试次数'], ['deadline', '截止时间']], st.sort, { id: 'tasksSort' });
    var orderSel = selectEl([['desc', '降序'], ['asc', '升序']], st.order, { id: 'tasksOrder' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'tasksSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索任务', qInput, 'grow'), fieldEl('任务状态', statusSel), fieldEl('所有者账号', ownerInput), fieldEl('助手 ID', agentInput),
        fieldEl('排序', sortSel), fieldEl('顺序', orderSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetTasksFilters }, '重置')));
    var deb = function () { st.q = qInput.value; st.owner = ownerInput.value.trim(); st.agent_id = agentInput.value.trim(); st.page = 1; cancelDebounce('tasks'); scheduleLoad('tasks', loadTasks, 320); };
    qInput.addEventListener('input', deb); ownerInput.addEventListener('input', deb); agentInput.addEventListener('input', deb);
    statusSel.addEventListener('change', function () { st.status = statusSel.value; st.page = 1; loadTasks(); });
    sortSel.addEventListener('change', function () { st.sort = sortSel.value; st.page = 1; loadTasks(); });
    orderSel.addEventListener('change', function () { st.order = orderSel.value; st.page = 1; loadTasks(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadTasks(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('tasks'); refreshTasksNow(); });
    screen.appendChild(form);
    var results = h('div', { id: 'tasksResults' });
    var pager = h('div', { id: 'tasksPager' });
    var count = h('p', { class: 'toolbarCount', id: 'tasksCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('任务列表', '服务端分页与组合筛选 · 终态时间为进入 done / failed / cancelled 等终态时的记录'),
      count, results, pager,
      h('p', { class: 'detailNote' }, '任务状态来自用户任务表，只读。终态时间从 admin_insights 迁移开始记录，迁移前已结束的历史任务显示“未知 / 未终态”，不伪造。任务成功率看板按任务创建日归组统计当前 done / failed 任务。')));
    tasksEls = { results: results, pager: pager, count: count };
    loadTasks();
  }

  /* ------------------------------------------------------------ groups */
  var groupsSt = { q: '', frozen: 'all', owner: '', sort: 'id', order: 'asc', page: 1, size: 15, data: null, seq: 0 };
  var groupsEls = {};

  async function loadGroups() {
    if (currentPage !== 'groups' || !groupsEls.results) return;
    var st = groupsSt, seq = ++st.seq;
    clear(groupsEls.results); groupsEls.results.appendChild(loadingBox('正在加载群聊…'));
    clear(groupsEls.pager);
    try {
      var d = await api('/admin/paged/groups' + queryString({
        q: st.q, frozen: st.frozen, owner: st.owner, sort: st.sort, order: st.order, page: st.page, size: st.size
      }));
      if (seq !== st.seq || currentPage !== 'groups') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderGroups();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'groups') return;
      if (err.status === 401) return;
      clear(groupsEls.results); groupsEls.results.appendChild(errorBox(err.message, loadGroups));
      clear(groupsEls.pager);
    }
  }

  function groupRow(g) {
    return h('tr', null,
      h('td', null, h('div', { class: 'cellMain' }, g.name || '—'), h('span', { class: 'cellSub mono' }, g.id)),
      h('td', null, h('div', { class: 'cellMain' }, g.owner_name || g.owner || '—'), h('span', { class: 'cellSub mono' }, g.owner || '—')),
      h('td', null, g.frozen ? badge('已冻结', 'danger') : badge('正常', 'ok')),
      h('td', null, h('div', { class: 'cellMain' }, fmtNum(g.people || 0) + ' 人'), h('span', { class: 'cellSub' }, '待接受邀请 ' + fmtNum(g.invited || 0))),
      h('td', null, fmtNum(g.assistants || 0) + ' 个'),
      h('td', null, fmtNum(g.messages || 0) + ' 条'),
      h('td', null, h('div', { class: 'rowActions' },
        smallButton('通知整改',function(){
          openActionDialog({title:'通知群主整改',text:'将以下整改要求发送给「'+g.name+'」群主。请勿填写举报人信息。',
            needReason:true,reasonLabel:'整改要求',run:function(why){return api('/admin/groups/'+encodeURIComponent(g.id)+'/warn',{method:'POST',body:{reason:why}});},
            successText:'已通知群主'});
        }),
        smallButton('处理记录',function(){auditSt.q='';auditSt.target=g.id;auditSt.action='group';auditSt.page=1;goToPage('audit');}),
        g.frozen
          ? h('button', { type: 'button', class: 'btn small primary', onclick: function () { askUnfreezeGroup(g); } }, '解冻')
          : h('button', { type: 'button', class: 'btn small dangerSoft', onclick: function () { askFreezeGroup(g); } }, '冻结'))));
  }

  function renderGroups() {
    var st = groupsSt, els = groupsEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '7' }, '没有符合条件的群聊。')));
    else items.forEach(function (g) { tbody.appendChild(groupRow(g)); });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, '群聊'), h('th', null, '群主'), h('th', null, '状态'), h('th', null, '成员'),
        h('th', null, '助手'), h('th', null, '消息数'), h('th', null, '操作'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 个群聊';
    renderPager(els.pager, st, loadGroups);
  }

  function askFreezeGroup(g) {
    openActionDialog({
      title: '冻结群聊', tone: 'danger', needReason: true, reasonLabel: '冻结原因',
      text: '将冻结群聊 ' + (g.name || '') + '（' + g.id + '）。冻结后成员仅可查看历史与退出，不能发送消息、邀请或变更群聊；解冻后可恢复写入。',
      run: function (why) { return api('/admin/groups/' + encodeURIComponent(g.id) + '/freeze', { method: 'POST', body: { frozen: true, reason: why } }); },
      successText: '群聊已冻结',
      after: function () { if (currentPage === 'groups') loadGroups(); }
    });
  }
  function askUnfreezeGroup(g) {
    openActionDialog({
      title: '解冻群聊', tone: 'primary', needReason: true, reasonLabel: '解冻原因',
      text: '将解冻群聊 ' + (g.name || '') + '（' + g.id + '），恢复成员发送消息、邀请与群聊变更。该操作会写入操作审计。',
      run: function (why) { return api('/admin/groups/' + encodeURIComponent(g.id) + '/freeze', { method: 'POST', body: { frozen: false, reason: why } }); },
      successText: '群聊已解冻',
      after: function () { if (currentPage === 'groups') loadGroups(); }
    });
  }

  function refreshGroupsNow() {
    if (currentPage !== 'groups') return;
    var st = groupsSt;
    st.q = $('groupsQ').value.trim(); st.frozen = $('groupsFrozen').value; st.owner = $('groupsOwner').value.trim();
    st.sort = $('groupsSort').value; st.order = $('groupsOrder').value; st.size = Number($('groupsSize').value); st.page = 1; loadGroups();
  }
  function resetGroupsFilters() {
    var st = groupsSt; st.q = ''; st.frozen = 'all'; st.owner = ''; st.sort = 'id'; st.order = 'asc'; st.size = 15; st.page = 1;
    ['groupsQ', 'groupsOwner'].forEach(function (id) { if ($(id)) $(id).value = ''; });
    if ($('groupsFrozen')) $('groupsFrozen').value = 'all'; if ($('groupsSort')) $('groupsSort').value = 'id';
    if ($('groupsOrder')) $('groupsOrder').value = 'asc'; if ($('groupsSize')) $('groupsSize').value = '15';
    loadGroups();
  }

  function mountGroups() {
    currentPage = 'groups'; groupsSt.seq++;
    var st = groupsSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'groupsQ', type: 'search', value: st.q, placeholder: '群聊 ID、群名、群主', maxlength: '64', autocomplete: 'off' });
    var frozenSel = selectEl([['all', '全部状态'], ['open', '正常'], ['frozen', '已冻结']], st.frozen, { id: 'groupsFrozen' });
    var ownerInput = h('input', { id: 'groupsOwner', type: 'search', value: st.owner, placeholder: '群主账号 ID', maxlength: '32', autocomplete: 'off' });
    var sortSel = selectEl([['id', '群聊 ID'], ['name', '群名'], ['people', '人数'], ['assistants', '助手数'], ['messages', '消息数']], st.sort, { id: 'groupsSort' });
    var orderSel = selectEl([['asc', '升序'], ['desc', '降序']], st.order, { id: 'groupsOrder' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'groupsSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索群聊', qInput, 'grow'), fieldEl('冻结状态', frozenSel), fieldEl('群主账号', ownerInput),
        fieldEl('排序', sortSel), fieldEl('顺序', orderSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetGroupsFilters }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('groups'); scheduleLoad('groups', loadGroups, 320); });
    ownerInput.addEventListener('input', function () { st.owner = ownerInput.value.trim(); st.page = 1; cancelDebounce('groups'); scheduleLoad('groups', loadGroups, 320); });
    frozenSel.addEventListener('change', function () { st.frozen = frozenSel.value; st.page = 1; loadGroups(); });
    sortSel.addEventListener('change', function () { st.sort = sortSel.value; st.page = 1; loadGroups(); });
    orderSel.addEventListener('change', function () { st.order = orderSel.value; st.page = 1; loadGroups(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadGroups(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('groups'); refreshGroupsNow(); });
    screen.appendChild(form);
    var results = h('div', { id: 'groupsResults' });
    var pager = h('div', { id: 'groupsPager' });
    var count = h('p', { class: 'toolbarCount', id: 'groupsCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('群聊列表', '成员/助手/消息数为实时摘要 · 冻结与解冻均要求原因并写入审计'),
      count, results, pager,
      h('p', { class: 'detailNote' }, '成员口径：已加入成员数 people（users 中值非空），invited 为受邀但尚未加入的人数；助手数为 group.agents 数量；消息数为 groupmessage 中该群的记录总数。')));
    groupsEls = { results: results, pager: pager, count: count };
    loadGroups();
  }


  /* ------------------------------------------------------------ content review */
  var reviewSt = { account: '', kind: 'all', start: '', end: '', reason: '', size: 15, page: 1, data: null, seq: 0, query: null };

  function reviewInvalidate() {
    var st = reviewSt; st.seq++; st.data = null; st.query = null; st.page = 1;
    var records = $('records'), pager = $('reviewPager'), count = $('reviewCount');
    if (records) clear(records);
    if (pager) clear(pager);
    if (count) count.textContent = '';
  }

  async function runReviewQuery() {
    var st = reviewSt;
    if (!st.query) return;
    var seq = ++st.seq;
    var records = $('records'), pager = $('reviewPager'), count = $('reviewCount');
    if (!records) return;
    clear(records); records.appendChild(loadingBox('正在检索授权范围内的消息…'));
    clear(pager); if (count) count.textContent = '';
    try {
      var d = await api('/admin/paged/review', { method: 'POST', body: Object.assign({}, st.query, { page: st.page }) });
      if (seq !== st.seq || currentPage !== 'review') return;
      st.data = d; st.page = Number(d.page) || 1;
      clear(records);
      var items = d.items || [];
      if (!items.length) {
        records.appendChild(emptyBox('该账号在所选日期与消息类型下没有记录。'));
      } else {
        var tbody = h('tbody');
        items.forEach(function (m) {
          tbody.appendChild(h('tr', null,
            h('td', { class: 'nowrap' }, fmtDT(m.created_at, '未知')),
            h('td', null, roleBadge(m)),
            h('td', null, h('div', { class: 'cellMain mono' }, m.sender || '—'), h('span', { class: 'cellSub mono' }, '→ ' + (m.recipient || '—'))),
            h('td', { class: 'bodyCell' }, h('div', { class: 'pre' }, m.body || '—'))));
        });
        records.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
          h('thead', null, h('tr', null, h('th', null, '时间'), h('th', null, '类型'), h('th', null, '发送方 → 接收方'), h('th', null, '消息内容'))), tbody)));
      }
      if (count) count.textContent = '共检索到 ' + fmtNum(d.total || 0) + ' 条消息 · 第 ' + st.page + ' / ' + Math.max(1, Number(d.pages) || 1) + ' 页';
      renderPager(pager, st, runReviewQuery);
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'review') return;
      if (err.status === 401) return;
      clear(records); records.appendChild(errorBox(err.message, runReviewQuery));
      clear(pager);
      if (count) count.textContent = '';
    }
  }

  function mountModeration(rules) {
    var screen=$('screen'), st={page:1}, seq=0;
    var results=h('div',{id:'moderationList'}), pager=h('div');
    var statuses={reply:'已回复',pending:'待处理',warn:'已警告',dismiss:'未认定违规'};
    var kinds={feedback:'意见反馈',friend:'好友私聊',agent:'助手会话',group:'群聊'};
    var select=selectEl([['pending','待处理'],['warn','已警告'],['dismiss','未认定违规'],['reply','已回复反馈'],['all','全部记录']], 'pending', {id:'reportStatus'});
    select.onchange=function(){st.page=1;load();};
    var phrase=h('input',{id:'rulePhrase',required:true,maxlength:64,placeholder:'输入要拦截的词或短语'});
    var create=h('form',{class:'formActions'},fieldEl('敏感词',phrase,'grow'),h('button',{class:'btn primary'},'添加并启用'));
    create.onsubmit=function(e){
      e.preventDefault();
      var value=phrase.value.trim();
      if(!value){showToast('请填写敏感词',true);return;}
      openActionDialog({title:'启用拦截规则？',text:'保存后包含「'+value+'」的新消息将无法发送，已有消息保持不变。',
        run:function(){return api('/admin/rules',{method:'POST',body:{phrase:value}});},
        after:function(){phrase.value='';st.page=1;load();}});
    };
    clear(screen);
    screen.appendChild(h('section',{class:'card formCard'},
      rules?cardHead('消息拦截规则','匹配好友、助手和群聊的新消息，包括附件消息中的文件名。按连续文本匹配，忽略大小写和全半角差异。不会扫描文件内容。'):
            cardHead('举报记录','查看原文需要填写原因。操作会记录在审计中。',fieldEl('处理状态',select)),
      rules?create:null,results,pager));

    function decide(r,decision){
      var warn=decision==='warn';
      openActionDialog({title:decision==='reply'?'回复反馈':warn?'确认违规并警告':'未认定违规',needReason:true,
        text:decision==='reply'?'回复将作为站内通知发送给反馈人。':'举报 #'+r.id+'。'+(warn?'将向发信账号或助手所有者发送警告。':'不会向被举报方发送通知。')+'回复仅发给举报人，提交后不能重复处理。',
        reasonLabel:decision==='reply'?'回复内容':'给举报人的回复',placeholder:'请说明处理依据，不要包含个人隐私',
        tone:warn?'danger':'primary',successText:'处理完成，已发送站内通知',
        run:function(why){return api('/admin/reports/'+r.id+'/decision',{method:'POST',body:{decision:decision,reason:why}});},after:load});
    }
    function reportRow(r){
      var evidence=h('div',{class:'reportEvidence',hidden:true});
      var view=h('button',{class:'btn ghost small',onclick:function(){
        if(!evidence.hidden){clear(evidence);evidence.hidden=true;view.textContent='查看证据';return;}
        openActionDialog({title:(r.kind==='feedback'?'查看反馈 #':'查看举报 #')+r.id,needReason:true,reasonLabel:'查阅原因',
          text:'仅显示被举报的消息、举报原因和复核回复。请勿复制或传播敏感信息。',
          successText:'已记录查阅操作',run:async function(why){
            var d=await api('/admin/reports/'+r.id+'/evidence',{method:'POST',body:{reason:why}});
            clear(evidence);evidence.hidden=false;view.textContent='收起证据';
            evidence.appendChild(h('div',null,h('strong',null,'举报原因'),h('p',null,d.reason),
              h('strong',null,r.kind==='feedback'?'反馈内容':'原消息'),h('p',null,d.body),
              d.reply?h('div',null,h('strong',null,'复核回复'),h('p',null,d.reply)):
              r.kind==='feedback'?h('button',{class:'btn primary',onclick:function(){decide(r,'reply');}},'回复反馈'):
              h('div',{class:'formActions'},
                h('button',{class:'btn danger',onclick:function(){decide(r,'warn');}},'确认违规并警告'),
                h('button',{class:'btn ghost',onclick:function(){decide(r,'dismiss');}},'未认定违规'))));
          }});
      }},'查看证据');
      return h('div',{class:'moderationItem'},
        h('div',{class:'cardHead'},h('div',null,h('strong',null,'#'+r.id+' · '+kinds[r.kind]+(r.kind==='feedback'?'':' · 消息 '+r.message_id)),
          h('span',{class:'cellSub'},'发信方 '+r.author+' · '+fmtDT(r.created_at)),
          r.actor?h('span',{class:'cellSub'},'复核人 '+r.actor+' · '+fmtDT(r.decided_at)):null),
          h('div',{class:'formActions'},badge(statuses[r.status],r.status==='warn'?'warn':'neutral'),view)),evidence);
    }
    function ruleRow(r){
      var label=r.enabled?'停用':'启用';
      return h('div',{class:'moderationItem cardHead'},h('strong',null,r.phrase),
        h('div',{class:'formActions'},badge(r.enabled?'生效中':'已停用',r.enabled?'ok':'neutral'),
        h('button',{class:'btn ghost small',onclick:function(){
          openActionDialog({title:label+'敏感词？',text:'规则 #'+r.id+' · '+r.phrase,
            run:function(){return api('/admin/rules/'+r.id,{method:'POST',body:{enabled:!r.enabled}});},after:load});
        }},label)));
    }
    async function load(){
      var n=++seq;
      clear(results);clear(pager);results.appendChild(loadingBox('正在读取…'));
      try{
        var data=await api((rules?'/admin/rules?':'/admin/reports?status='+select.value+'&')+'page='+st.page);
        if(n!==seq||!results.isConnected)return;
        if(st.page>1&&!data.items.length){st.page=Math.max(1,data.pages);return load();}
        clear(results);st.data=data;
        if(!data.items.length)results.appendChild(h('p',{class:'detailNote'},rules?'尚未添加拦截规则。':'当前状态下暂无举报。'));
        data.items.forEach(function(r){results.appendChild(rules?ruleRow(r):reportRow(r));});
        renderPager(pager,st,load);
      }catch(err){if(n===seq){clear(results);results.appendChild(errorBox(err.message,load));}}
    }
    load();
  }

  function mountReview() {
    currentPage = 'review'; reviewSt.seq++;
    var st = reviewSt, screen = $('screen'); clear(screen);
    st.account = ''; st.reason = ''; st.kind = 'all'; st.page = 1; st.data = null; st.query = null;
    if (!st.start) st.start = shiftDay(beijingToday(), -6);
    if (!st.end) st.end = beijingToday();
    var accountInput = h('input', { id: 'reviewAccount', type: 'search', placeholder: '完整账号', maxlength: '32', autocomplete: 'off' });
    var kindSel = selectEl([['all', '全部'], ['friend', '好友私聊'], ['agent', '助手会话']], st.kind, { id: 'reviewKind' });
    var startInput = h('input', { id: 'reviewStart', type: 'date', value: st.start });
    var endInput = h('input', { id: 'reviewEnd', type: 'date', value: st.end });
    var reasonInput = h('input', { id: 'reviewReason', type: 'text', placeholder: '说明审核目的', maxlength: '120', autocomplete: 'off' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'reviewSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('审核账号', accountInput), fieldEl('消息类型', kindSel), fieldEl('开始日期', startInput), fieldEl('结束日期', endInput),
        fieldEl('审核原因', reasonInput, 'grow'), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '查询记录'),
        h('button', { type: 'button', class: 'btn ghost', onclick: function () {
          accountInput.value = ''; reasonInput.value = ''; kindSel.value = 'all'; startInput.value = shiftDay(beijingToday(), -6); endInput.value = beijingToday(); sizeSel.value = '15';
          reviewInvalidate();
        } }, '重置')));
    accountInput.addEventListener('input', function () { st.account = accountInput.value; reviewInvalidate(); });
    reasonInput.addEventListener('input', function () { st.reason = reasonInput.value; reviewInvalidate(); });
    kindSel.addEventListener('change', function () { st.kind = kindSel.value; reviewInvalidate(); });
    startInput.addEventListener('change', function () { st.start = startInput.value; reviewInvalidate(); });
    endInput.addEventListener('change', function () { st.end = endInput.value; reviewInvalidate(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); reviewInvalidate(); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var records = $('records'), pager = $('reviewPager'), count = $('reviewCount');
      var id = accountInput.value.trim(), why = reasonInput.value.trim();
      var start = startInput.value, end = endInput.value, size = Number(sizeSel.value);
      reviewInvalidate();
      if (!id) { records.appendChild(errorBox('请填写完整账号 ID。')); return; }
      if (!why) { records.appendChild(errorBox('请填写审核原因；每次审核查询都会写入操作审计。')); return; }
      if (!start || !end) { records.appendChild(errorBox('请选择开始和结束日期。')); return; }
      if (start > end) { records.appendChild(errorBox('开始日期不能晚于结束日期。')); return; }
      st.account = id; st.reason = why; st.kind = kindSel.value; st.start = start; st.end = end; st.size = size; st.page = 1;
      st.query = { id: id, start: start, end: end, kind: st.kind, reason: why, limit: size };
      runReviewQuery();
    });
    screen.appendChild(form);
    var records = h('div', { id: 'records' });
    var pager = h('div', { id: 'reviewPager' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('内容审核', '按账号与北京时间日期范围检索其参与的好友私聊 / 助手会话消息；查询需填写原因并写入审计'),
      h('p', { class: 'toolbarCount', id: 'reviewCount' }), records, pager,
      h('p', { class: 'detailNote' }, '口径：仅消息正文与收发方元数据，来源为 ops_private_messages 视图（好友私聊 + 助手会话）；不包含群聊消息。为确保每次访问都可追溯，每次查询都会以“审核原因 + 日期范围 + 类型 + 页码”写入操作审计；修改账号 / 原因 / 条件会立即清空旧结果并丢弃在途响应，需重新查询。')));
  }

  /* ------------------------------------------------------------ appeals */
  var appealsSt = { q: '', status: 'all', sort: 'priority', page: 1, size: 15, data: null, seq: 0 };
  var appealsEls = {};
  var pendingAppeal = null;
  var appealBusy = false;

  function setAppealBusy(busy) {
    appealBusy = !!busy;
    var btns = document.querySelectorAll('#appealDialog [data-appeal-decide], #appealDialog [data-appeal-cancel]');
    Array.prototype.forEach.call(btns, function (b) { b.disabled = !!busy; });
  }
  function closeAppealDialog() {
    var dlg = $('appealDialog');
    if (dlg.open) dlg.close();
    pendingAppeal = null; setAppealBusy(false);
  }
  function openAppealDialog(a) {
    var dlg = $('appealDialog');
    pendingAppeal = a; setAppealBusy(false);
    $('appealContext').textContent = '账号 ' + (a.user_name || '') + '（' + (a.user_id || '') + '）· 申诉 #' + (a.id || '') + ' · 提交于 ' + fmtDT(a.created_at, '未知');
    $('appealQuote').textContent = a.body || '（无内容）';
    $('appealReply').value = '';
    $('appealError').textContent = '';
    if (!dlg.open) { if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', ''); }
    setTimeout(function () { $('appealReply').focus(); }, 30);
  }
  async function decideAppeal(approve) {
    if (!pendingAppeal || appealBusy) return;
    var a = pendingAppeal;
    var reply = $('appealReply').value.trim();
    if (!reply) { $('appealError').textContent = '请填写复核回复，申诉人会看到该回复。'; $('appealReply').focus(); return; }
    if (reply.length > 500) { $('appealError').textContent = '复核回复不能超过 500 个字符。'; return; }
    $('appealError').textContent = '';
    setAppealBusy(true);
    try {
      await api('/admin/appeals/' + encodeURIComponent(a.id), { method: 'POST', body: { approve: !!approve, reply: reply } });
      var wasApprove = !!approve;
      closeAppealDialog();
      showToast(wasApprove ? '申诉已批准，账号已解封' : '申诉已驳回');
      if (currentPage === 'appeals') loadAppeals();
    } catch (err) {
      if (err.status === 401) { closeAppealDialog(); return; }
      $('appealError').textContent = err.message || '复核提交失败';
      setAppealBusy(false);
    }
  }
  function wireAppealDialog() {
    var dlg = $('appealDialog');
    var cancel = dlg.querySelector('[data-appeal-cancel]');
    if (cancel) cancel.addEventListener('click', function () { if (!appealBusy) closeAppealDialog(); });
    Array.prototype.forEach.call(dlg.querySelectorAll('[data-appeal-decide]'), function (btn) {
      btn.addEventListener('click', function () { decideAppeal(btn.getAttribute('data-appeal-decide') === 'true'); });
    });
    dlg.addEventListener('close', function () { pendingAppeal = null; setAppealBusy(false); });
  }

  async function loadAppeals() {
    if (currentPage !== 'appeals' || !appealsEls.results) return;
    var st = appealsSt, seq = ++st.seq;
    clear(appealsEls.results); appealsEls.results.appendChild(loadingBox('正在加载申诉…'));
    clear(appealsEls.pager);
    try {
      var d = await api('/admin/paged/appeals' + queryString({ q: st.q, status: st.status, sort: st.sort, page: st.page, size: st.size }));
      if (seq !== st.seq || currentPage !== 'appeals') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderAppeals();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'appeals') return;
      if (err.status === 401) return;
      clear(appealsEls.results); appealsEls.results.appendChild(errorBox(err.message, loadAppeals));
      clear(appealsEls.pager);
    }
  }

  function appealRow(a) {
    var actions = a.status === 'pending'
      ? h('button', { type: 'button', class: 'btn small primary', onclick: function () { openAppealDialog(a); } }, '复核')
      : h('span', { class: 'small muted' }, '已处理');
    return h('tr', null,
      h('td', null, h('div', { class: 'cellMain' }, a.user_name || '—'), h('span', { class: 'cellSub mono' }, a.user_id)),
      h('td', { class: 'bodyCell' }, h('div', { class: 'pre' }, a.body || '—')),
      h('td', null, badge(appealStatusLabel(a.status), appealStatusTone(a.status))),
      h('td', { class: 'nowrap' }, fmtDT(a.created_at, '未知')),
      h('td', { class: 'bodyCell' }, a.reply ? h('div', { class: 'pre' }, a.reply) : h('span', { class: 'muted' }, '—'),
        h('span', { class: 'cellSub' }, a.decided_at ? fmtDT(a.decided_at, '—') + (a.actor ? ' · ' + a.actor : '') : '')),
      h('td', null, actions));
  }

  function renderAppeals() {
    var st = appealsSt, els = appealsEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '6' }, '当前没有符合条件的申诉。')));
    else items.forEach(function (a) { tbody.appendChild(appealRow(a)); });
    var wrap = h('div', { id: 'appeals' }, h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, '申诉人'), h('th', null, '申诉内容'), h('th', null, '状态'),
        h('th', null, '提交时间'), h('th', null, '复核回复'), h('th', null, '操作'))), tbody)));
    els.results.appendChild(wrap);
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 条申诉 · 待处理优先';
    renderPager(els.pager, st, loadAppeals);
  }

  function refreshAppealsNow() {
    if (currentPage !== 'appeals') return;
    var st = appealsSt;
    st.q = $('appealsQ').value.trim(); st.status = $('appealsStatus').value; st.sort = $('appealsSort').value;
    st.size = Number($('appealsSize').value); st.page = 1; loadAppeals();
  }
  function resetAppealsFilters() {
    var st = appealsSt; st.q = ''; st.status = 'all'; st.sort = 'priority'; st.size = 15; st.page = 1;
    if ($('appealsQ')) $('appealsQ').value = ''; if ($('appealsStatus')) $('appealsStatus').value = 'all';
    if ($('appealsSort')) $('appealsSort').value = 'priority'; if ($('appealsSize')) $('appealsSize').value = '15';
    loadAppeals();
  }

  function mountAppeals() {
    currentPage = 'appeals'; appealsSt.seq++;
    var st = appealsSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'appealsQ', type: 'search', value: st.q, placeholder: '账号、昵称或申诉内容', maxlength: '64', autocomplete: 'off' });
    var statusSel = selectEl([['all', '全部状态'], ['pending', '待处理'], ['approved', '已批准'], ['rejected', '已驳回']], st.status, { id: 'appealsStatus' });
    var sortSel = selectEl([['priority', '待处理优先'], ['created', '最新提交']], st.sort, { id: 'appealsSort' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'appealsSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索申诉', qInput, 'grow'), fieldEl('处理状态', statusSel), fieldEl('排序', sortSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetAppealsFilters }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('appeals'); scheduleLoad('appeals', loadAppeals, 320); });
    statusSel.addEventListener('change', function () { st.status = statusSel.value; st.page = 1; loadAppeals(); });
    sortSel.addEventListener('change', function () { st.sort = sortSel.value; st.page = 1; loadAppeals(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadAppeals(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('appeals'); refreshAppealsNow(); });
    screen.appendChild(form);
    var results = h('div', { id: 'appealsResults' });
    var pager = h('div', { id: 'appealsPager' });
    var count = h('p', { class: 'toolbarCount', id: 'appealsCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('申诉复核', '仅普通账号申诉 · 批准仅对已封禁账号生效并自动解封 · 复核必须填写回复并写入审计'),
      count, results, pager));
    appealsEls = { results: results, pager: pager, count: count };
    loadAppeals();
  }

  /* ------------------------------------------------------------ audit */
  var auditSt = { q: '', target: '', action: '', page: 1, size: 15, data: null, seq: 0 };
  var auditEls = {};

  async function loadAudit() {
    if (currentPage !== 'audit' || !auditEls.results) return;
    var st = auditSt, seq = ++st.seq;
    clear(auditEls.results); auditEls.results.appendChild(loadingBox('正在加载操作审计…'));
    clear(auditEls.pager);
    try {
      var d = await api('/admin/paged/audit' + queryString({ q: st.q, target: st.target, action: st.action, page: st.page, size: st.size }));
      if (seq !== st.seq || currentPage !== 'audit') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderAudit();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'audit') return;
      if (err.status === 401) return;
      clear(auditEls.results); auditEls.results.appendChild(errorBox(err.message, loadAudit));
      clear(auditEls.pager);
    }
  }

  function renderAudit() {
    var st = auditSt, els = auditEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '5' }, '没有符合条件的审计记录。')));
    else items.forEach(function (e) {
      tbody.appendChild(h('tr', null,
        h('td', { class: 'monoCell' }, String(e.id)),
        h('td', { class: 'nowrap' }, fmtDT(e.created_at, '未知')),
        h('td', { class: 'monoCell' }, e.actor || '—'),
        h('td', { class: 'monoCell' }, e.target || '—'),
        h('td', { class: 'bodyCell' }, h('span', { class: 'monoCell pre' }, e.action || '—'))));
    });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'ID'), h('th', null, '时间（北京时间）'), h('th', null, '操作人'), h('th', null, '目标'), h('th', null, '动作'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 条审计记录 · 最新在前';
    renderPager(els.pager, st, loadAudit);
  }

  function refreshAuditNow() {
    if (currentPage !== 'audit') return;
    var st = auditSt;
    st.q = $('auditQ').value.trim(); st.target = $('auditTarget').value.trim(); st.action = $('auditAction').value;
    st.size = Number($('auditSize').value); st.page = 1; loadAudit();
  }
  function resetAuditFilters() {
    var st = auditSt; st.q = ''; st.target = ''; st.action = ''; st.size = 15; st.page = 1;
    ['auditQ', 'auditTarget'].forEach(function (id) { if ($(id)) $(id).value = ''; });
    if ($('auditAction')) $('auditAction').value = ''; if ($('auditSize')) $('auditSize').value = '15';
    loadAudit();
  }

  function mountAudit() {
    currentPage = 'audit'; auditSt.seq++;
    var st = auditSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'auditQ', type: 'search', value: st.q, placeholder: '动作、操作人或目标', maxlength: '64', autocomplete: 'off' });
    var targetInput = h('input', { id: 'auditTarget', type: 'search', value: st.target, placeholder: '目标账号 / 助手 / 群聊 ID', maxlength: '32', autocomplete: 'off' });
    var actionSel = selectEl([['', '全部动作'], ['disable', '封号'], ['enable', '解封'], ['logout', '注销会话'], ['review', '内容审核'], ['appeal', '申诉复核'],
      ['agent', '助手操作（暂停 / 恢复 / 吊销）'], ['settings', '系统设置'], ['group', '群聊治理'], ['notification', '通知发布'], ['storage', '存储配额'], ['moderation', '内容治理'], ['security', '安全策略']], st.action, { id: 'auditAction' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'auditSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索审计', qInput, 'grow'), fieldEl('目标 ID', targetInput), fieldEl('动作类别', actionSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        smallButton('导出筛选结果（不含备注）',exportAudit),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetAuditFilters }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('audit'); scheduleLoad('audit', loadAudit, 320); });
    targetInput.addEventListener('input', function () { st.target = targetInput.value.trim(); st.page = 1; cancelDebounce('audit'); scheduleLoad('audit', loadAudit, 320); });
    actionSel.addEventListener('change', function () { st.action = actionSel.value; st.page = 1; loadAudit(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadAudit(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('audit'); refreshAuditNow(); });
    screen.appendChild(form);
    var results = h('div', { id: 'auditResults' });
    var pager = h('div', { id: 'auditPager' });
    var count = h('p', { class: 'toolbarCount', id: 'auditCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('操作审计', '关键后台写操作留痕 · 服务端分页与组合筛选 · 审计记录只读'),
      count, results, pager,
      h('p', { class: 'detailNote' }, '审计记录包含后台封号/解封/注销会话、助手暂停/恢复/吊销、群聊冻结/解冻、申诉复核、内容审核查询、系统设置修改与通知发布；动作字符串保留原因与参数以便追溯。')));
    auditEls = { results: results, pager: pager, count: count };
    loadAudit();
  }


  /* ------------------------------------------------------------ security center */
  var securitySt = { days: 7, data: null, seq: 0 };

  async function loadSecurity() {
    if (currentPage !== 'security') return;
    var st = securitySt, seq = ++st.seq;
    var body = $('securityBody');
    if (!body) return;
    clear(body); body.appendChild(loadingBox('正在加载安全中心…'));
    try {
      var d = await api('/admin/security?days=' + encodeURIComponent(String(st.days)));
      if (seq !== st.seq || currentPage !== 'security') return;
      st.data = d; renderSecurity(d);
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'security') return;
      if (err.status === 401) return;
      clear(body); body.appendChild(errorBox(err.message, loadSecurity));
    }
  }

  function renderSecurity(d) {
    var body = $('securityBody');
    if (!body) return;
    clear(body);
    var totals = d.totals || {}, alerts = d.alerts || {};
    body.appendChild(detailSection('loginAlerts','异常登录告警','近 10 分钟 · 同一 IP 失败至少 '+d.failure_alert+' 次 · 最多 50 条',
      ['来源 IP','失败次数','账号数','最近失败','操作'],d.suspicious.map(function(r){
        return [r.source_ip,r.failures,r.accounts,fmtDT(r.latest),h('button',{class:'btn ghost small',onclick:function(){
          $('blockIP').value=r.source_ip; $('blockIP').focus();
        }},'填入封禁表单')];
      }),'目前没有达到阈值的来源。'));
    if (d.partial_today) body.appendChild(h('div', { class: 'alertBanner warn' }, h('span', null, '今日（' + fmtDT(d.today, '未知') + '，北京时间）仍在进行中，当前统计为截至 ' + fmtDT(d.generated_at, '未知') + ' 的不完整数据。')));
    body.appendChild(statGrid([
      statCard('登录成功', fmtNum(totals.successful || 0), '不含注册事件 · 近 ' + d.days + ' 天', 'ok'),
      statCard('登录失败', fmtNum(totals.failed || 0), '密码错误 / 账号停用等', 'danger'),
      statCard('失败登录率', totals.failure_rate === null || totals.failure_rate === undefined ? '—' : fmtPct(totals.failure_rate, 1), '失败 ÷ (成功 + 失败)；无登录时为 —', 'warn'),
      statCard('有失败登录的账号', fmtNum(totals.accounts_with_failures || 0), '去重账号数', 'info'),
      statCard('当前活跃会话', fmtNum(d.active_sessions || 0), '尚未过期的用户会话', 'brand'),
      statCard('近 24h 未知 401', fmtNum(alerts.unknown_401 || 0), '未关联有效助手的 401 请求', 'warn')
    ]));
    var trend = d.trend || [];
    var charts = h('div', { class: 'chartsGrid' });
    charts.appendChild(chartCard('登录成功 / 失败趋势', '近 ' + d.days + ' 天 · 按北京时间日界 · 成功 ' + fmtNum(totals.successful || 0) + ' · 失败 ' + fmtNum(totals.failed || 0),
      legendEl([{ label: '成功登录', legend: 'Ok' }, { label: '失败登录', legend: 'Danger' }]),
      barChartSvg(trend.map(function (x) { return { day: x.day, logins: x.logins, failures: x.failures }; }),
        [{ key: 'logins', label: '成功登录', cls: 'barOk', legend: 'Ok' }, { key: 'failures', label: '失败登录', cls: 'barDanger', legend: 'Danger' }], '登录成功与失败趋势')));
    charts.appendChild(chartCard('智能体请求异常趋势', '近 ' + d.days + ' 天 · 全部调用 ' + fmtNum(alerts.calls || 0) + ' · 服务端错误 ' + fmtNum(alerts.server_errors || 0) + ' · 未知 401 ' + fmtNum(alerts.unknown_401 || 0) + ' · 慢请求 ' + fmtNum(alerts.slow || 0),
      legendEl([{ label: '请求总数', legend: 'Info' }, { label: '异常请求', legend: 'Danger' }]),
      barChartSvg(trend.map(function (x) { return { day: x.day, requests: x.requests, request_errors: x.request_errors }; }),
        [{ key: 'requests', label: '请求总数', cls: 'barInfo', legend: 'Info' }, { key: 'request_errors', label: '异常请求', cls: 'barDanger', legend: 'Danger' }], '智能体请求异常趋势')));
    body.appendChild(charts);

    var reasonRows = (d.reasons || []).map(function (r) { return [loginReasonLabel(r.reason), fmtNum(r.count || 0)]; });
    body.appendChild(detailSection('', '失败原因分布', '近 ' + d.days + ' 天 · 北京时间日界', ['失败原因', '次数'], reasonRows, '所选周期内没有失败登录。'));
    var topRows = (d.top_failed || []).map(function (u) { return [h('span', { class: 'monoCell' }, u.id), h('span', null, u.name || '—'), fmtNum(u.failures || 0), fmtDT(u.last_failure, '未知')]; });
    body.appendChild(detailSection('', '高频失败账号', '仅普通账号 · Top 10', ['账号', '昵称', '失败次数', '最近失败'], topRows, '没有失败登录账号。'));
    var recentRows = (d.recent_failures || []).map(function (e) { return [fmtDT(e.occurred_at, '未知'), h('span', { class: 'monoCell' }, e.account_id || '—'), e.source_ip || '未知', e.method || '—', loginReasonLabel(e.reason)]; });
    body.appendChild(detailSection('', '最近失败登录', '最新 20 条', ['发生时间', '账号', '来源 IP', '方式', '原因'], recentRows, '暂无失败登录事件。'));
    var auditRows = (d.recent_audit || []).map(function (e) { return [fmtDT(e.created_at, '未知'), e.actor || '—', e.target || '—', h('span', { class: 'monoCell pre' }, e.action || '—')]; });
    body.appendChild(detailSection('', '最近后台操作', '最新 10 条 · 完整列表见操作审计', ['时间', '操作人', '目标', '动作'], auditRows, '暂无审计记录。'));
    body.appendChild(notesDetails('安全中心口径与限制', d.notes));
  }

  function factorPanel(){
    var box=h('section',{class:'card formCard'},loadingBox('读取验证器状态…'));
    async function load(){
      try {
        var enabled=(await api('/admin/factor')).enabled;
        if(!box.isConnected)return;
        clear(box);
        box.appendChild(cardHead('管理员二次验证','默认关闭，可按需开启。开启后登录需要验证器动态码。开启或关闭后所有后台会话将退出。',badge(enabled?'已开启':'已关闭',enabled?'ok':'neutral')));
        var password=h('input',{id:'factorPassword',type:'password',autocomplete:'current-password',required:true});
        var code=h('input',{id:'factorCode',inputmode:'numeric',autocomplete:'one-time-code',required:true,pattern:'[0-9]{6}',maxlength:6});
        var error=h('div',{class:'formStatus error',role:'alert'});
        var submit=h('button',{class:'btn '+(enabled?'danger':'primary')},enabled?'关闭二次验证':'绑定验证器');
        var form=h('form',{class:'formCard'},fieldEl('管理员密码',password,'formRow'),enabled?fieldEl('新的六位动态码',code,'formRow'):null,
          h('div',{class:'formActions'},submit),error);
        var confirming=false, timer;
        form.onsubmit=async function(e){
          e.preventDefault();
          if(submit.disabled)return;
          submit.disabled=true;error.textContent='';
          try {
            if(enabled||confirming){
              var proof={code:code.value};
              if(enabled) proof.password=password.value;
              await api('/admin/factor/'+(enabled?'disable':'confirm'),{method:'POST',body:proof});
              clearTimeout(timer);
              showLogin(enabled?'二次验证已解除，请重新登录':'二次验证已启用。请等待下一组动态码再登录。');
            }else{
              var data=await api('/admin/factor/start',{method:'POST',body:{password:password.value}});
              if(!box.isConnected)return;
              confirming=true;clear(form);
              submit.textContent='确认启用';
              form.appendChild(h('div',{class:'factorSetup'},
                h('img',{src:data.qr,alt:'绑定验证器二维码'}),
                h('div',null,h('strong',null,'请在 5 分钟内扫码并绑定'),
                  h('p',null,'请勿分享二维码。妥善保存以下一次性恢复码，丢失设备时可配合管理员密码登录并解除绑定。'),
                  h('code',{id:'recoveryCode'},data.recovery),
                  h('label',{class:'checkRow'},h('input',{type:'checkbox',required:true}),'我已离线保存恢复码'))));
              form.appendChild(fieldEl('验证器六位动态码',code,'formRow'));
              form.appendChild(h('div',{class:'formActions'},submit,h('button',{type:'button',class:'btn ghost',onclick:function(){
                clearTimeout(timer);clear(form);load();
              }},'取消')));
              form.appendChild(error);
              timer=setTimeout(function(){clear(form);if(box.isConnected)load();},300000);
            }
          }catch(err){error.textContent=err.message;}
          finally{password.value='';code.value='';submit.disabled=false;}
        };
        box.appendChild(form);
      }catch(err){clear(box);box.appendChild(errorBox(err.message,load));}
    }
    load();return box;
  }

  function blockPanel(){
    var address=h('input',{id:'blockIP',placeholder:'IPv4 或 IPv6',required:true,maxlength:45});
    var hours=h('input',{id:'blockHours',type:'number',value:24,min:1,max:720,required:true});
    var results=h('div',{id:'blockResults'}),pager=h('div'),st={page:1};
    var form=h('form',{class:'formActions'},fieldEl('来源 IP',address),fieldEl('封禁小时数',hours),h('button',{class:'btn danger'},'限时封禁'));
    var box=h('section',{class:'card formCard'},cardHead('IP 黑名单','限制该地址访问用户和助手业务接口，不影响独立后台。共享出口可能影响多名用户。'),form,results,pager);
    function change(ip,duration){
      openActionDialog({title:duration?'确认限时封禁':'提前解封',text:ip+(duration?' · '+duration+' 小时':''),needReason:true,tone:duration?'danger':'primary',
        run:function(why){
          var payload={address:ip,reason:why};
          if(duration)payload.hours=duration;
          return api('/admin/ip-blocks'+(duration?'':'/remove'),{method:'POST',body:payload});
        },after:function(){address.value='';st.page=1;load();}});
    }
    form.onsubmit=function(e){e.preventDefault();change(address.value.trim(),Number(hours.value));};
    async function load(){
      try{
        st.data=await api('/admin/ip-blocks?page='+st.page);
        clear(results);
        results.appendChild(detailSection('','生效中','到期自动恢复',['IP','到期时间','原因','操作'],st.data.items.map(function(r){
          return [r.address,fmtDT(r.expires_at),r.reason,h('button',{class:'btn ghost small',onclick:function(){change(r.address);}},'解封')];
        }),'暂无封禁地址'));
        renderPager(pager,st,load);
      }catch(err){clear(results);results.appendChild(errorBox(err.message,load));}
    }
    load();return box;
  }

  function loginEventsPanel(){
    var q=h('input',{id:'loginEventsQuery',maxlength:64,placeholder:'完整账号或 IP'});
    var status=selectEl([['all','全部结果'],['success','成功'],['failure','失败']],'all',{'aria-label':'登录结果'});
    var list=h('div'),seq=0,query='',filter='all';
    async function load(page){
      var n=++seq;
      try{
        var rows=await api('/admin/login-events'+queryString({q:query,result:filter,page:page}));
        if(n!==seq)return;
        clear(list);
        if(!rows.length)list.append(h('p',{class:'detailNote'},'没有匹配的登录记录'));
        rows.slice(0,15).forEach(function(r){
          list.append(h('div',{class:'opsLine'},h('div',null,h('strong',null,r.account_id||'未知账号'),
            h('span',{class:'cellSub'},fmtDT(r.occurred_at)+' · '+(r.source_ip||'未知 IP')+' · '+r.method)),
            badge(r.success?'成功':loginReasonLabel(r.reason),r.success?'ok':'danger')));
        });
        list.append(pageControls(page,rows.length>15,load));
      }catch(err){clear(list);list.append(errorBox(err.message,function(){load(page);}));}
    }
    load(1);
    return h('section',{class:'card'},cardHead('用户登录日志','包含注册和登录事件。可在系统设置配置保留天数。'),
      h('form',{class:'filterGrid',onsubmit:function(e){e.preventDefault();query=q.value;filter=status.value;load(1);}},
        q,status,h('button',{class:'btn primary'},'查找记录')),list);
  }

  function mountSecurity() {
    currentPage = 'security'; securitySt.seq++;
    var st = securitySt, screen = $('screen'); clear(screen);
    var daysSel = selectEl([['7', '近 7 天'], ['14', '近 14 天'], ['30', '近 30 天']], String(st.days), { id: 'securityDays', 'aria-label': '统计周期' });
    daysSel.addEventListener('change', function () { st.days = Number(daysSel.value); loadSecurity(); });
    var toolbar = h('div', { class: 'card' }, h('div', { class: 'cardHead' },
      h('div', null, h('p', { class: 'eyebrow' }, 'SECURITY OVERVIEW'), h('h2', null, '安全中心'), h('p', { class: 'cardSub' }, '管理验证器与 IP 限制，查看登录异常和助手请求。')),
      h('div', { class: 'cardTools' }, fieldEl('统计周期', daysSel), h('button', { type: 'button', class: 'btn small ghost', onclick: function () { loadSecurity(); } }, '刷新'))));
    screen.appendChild(toolbar);
    screen.appendChild(factorPanel());
    screen.appendChild(blockPanel());
    screen.appendChild(loginEventsPanel());
    var body = h('div', { id: 'securityBody', class: 'stack' });
    screen.appendChild(body);
    loadSecurity();
  }

  /* ------------------------------------------------------------ notifications */
  var noticesSt = { q: '', scope: 'all', page: 1, size: 15, data: null, seq: 0 };
  var noticesEls = {};

  async function loadNotices() {
    if (currentPage !== 'notices' || !noticesEls.results) return;
    var st = noticesSt, seq = ++st.seq;
    clear(noticesEls.results); noticesEls.results.appendChild(loadingBox('正在加载通知记录…'));
    clear(noticesEls.pager);
    try {
      var d = await api('/admin/notifications' + queryString({ q: st.q, scope: st.scope, page: st.page, size: st.size }));
      if (seq !== st.seq || currentPage !== 'notices') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderNotices();
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'notices') return;
      if (err.status === 401) return;
      clear(noticesEls.results); noticesEls.results.appendChild(errorBox(err.message, loadNotices));
      clear(noticesEls.pager);
    }
  }

  function renderNotices() {
    var st = noticesSt, els = noticesEls;
    if (!els.results) return;
    clear(els.results);
    var data = st.data || { items: [], total: 0 };
    var items = data.items || [];
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '6' }, '还没有符合条件的通知记录。')));
    else items.forEach(function (n) {
      tbody.appendChild(h('tr', null,
        h('td', { class: 'monoCell' }, String(n.id)),
        h('td', { class: 'bodyCell' }, h('div', { class: 'cellMain' }, n.title || '—'), h('div', { class: 'pre small' }, n.body || '')),
        h('td', null, n.recipient ? badge('指定用户', 'brand') : badge('全员广播', 'info')),
        h('td', null, n.recipient ? h('div', null, h('div', { class: 'cellMain' }, n.recipient_name || '—'), h('span', { class: 'cellSub mono' }, n.recipient)) : h('span', { class: 'muted small' }, '全部普通用户')),
        h('td', { class: 'monoCell' }, n.created_by || '—'),
        h('td', { class: 'nowrap' }, fmtDT(n.created_at, '未知'))));
    });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'ID'), h('th', null, '标题与内容'), h('th', null, '范围'), h('th', null, '接收用户'), h('th', null, '发布人'), h('th', null, '发布时间'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(data.total || 0) + ' 条持久化通知 · 最新在前';
    renderPager(els.pager, st, loadNotices);
  }

  function refreshNoticesNow() {
    if (currentPage !== 'notices') return;
    var st = noticesSt;
    st.q = $('noticesQ').value.trim(); st.scope = $('noticesScope').value; st.size = Number($('noticesSize').value); st.page = 1; loadNotices();
  }
  function resetNoticesFilters() {
    var st = noticesSt; st.q = ''; st.scope = 'all'; st.size = 15; st.page = 1;
    if ($('noticesQ')) $('noticesQ').value = ''; if ($('noticesScope')) $('noticesScope').value = 'all'; if ($('noticesSize')) $('noticesSize').value = '15';
    loadNotices();
  }

  function mountNotices() {
    currentPage = 'notices'; noticesSt.seq++;
    var st = noticesSt, screen = $('screen'); clear(screen);
    var titleInput = h('input', { id: 'noticeTitle', type: 'text', placeholder: '简明说明通知主题', maxlength: '100', autocomplete: 'off' });
    var bodyInput = h('textarea', { id: 'noticeBody', rows: '4', placeholder: '填写通知正文（最多 1000 字符）', maxlength: '1000' });
    var recipientInput = h('input', { id: 'noticeRecipient', type: 'search', placeholder: '留空 = 向全部普通用户广播；或填写完整账号 ID', maxlength: '32', autocomplete: 'off' });
    var publishBtn = h('button', { type: 'submit', class: 'btn primary' }, '发布通知');
    var formError = h('p', { id: 'noticeError', class: 'formError', role: 'alert' });
    var compose = h('form', { id: 'noticeForm', class: 'card formCard', novalidate: true },
      h('div', { class: 'cardHead' }, h('div', null, h('h2', null, '发布系统通知'),
        h('p', { class: 'cardSub' }, '持久化保存到 notification 表；全员通知写入 recipient=NULL，指定通知必须指向已存在的普通账号。发布写入操作审计。'))),
      h('div', { class: 'formGrid' },
        h('div', { class: 'formRow full' }, fieldEl('通知标题', titleInput)),
        h('div', { class: 'formRow full' }, fieldEl('通知内容', bodyInput)),
        h('div', { class: 'formRow full' }, fieldEl('接收用户（留空为全员）', recipientInput))),
      formError,
      h('div', { class: 'formActions' }, publishBtn,
        h('span', { class: 'small muted' }, '发布后不可在此界面撤回或删除')));
    compose.addEventListener('submit', async function (e) {
      e.preventDefault();
      if (publishBtn.disabled) return;
      var title = titleInput.value.trim(), body = bodyInput.value.trim(), recipient = recipientInput.value.trim();
      formError.textContent = '';
      if (!title) { formError.textContent = '请填写通知标题。'; titleInput.focus(); return; }
      if (!body) { formError.textContent = '请填写通知内容。'; bodyInput.focus(); return; }
      if (title.length > 100) { formError.textContent = '通知标题不能超过 100 个字符。'; return; }
      if (body.length > 1000) { formError.textContent = '通知内容不能超过 1000 个字符。'; return; }
      publishBtn.disabled = true; publishBtn.textContent = '发布中…';
      try {
        await api('/admin/notifications', { method: 'POST', body: { title: title, body: body, recipient: recipient || null } });
        titleInput.value = ''; bodyInput.value = ''; recipientInput.value = '';
        showToast(recipient ? '已发布指定用户通知' : '已发布全员通知');
        if (currentPage === 'notices') loadNotices();
      } catch (err) {
        if (err.status !== 401) formError.textContent = err.message || '通知发布失败';
      } finally {
        publishBtn.disabled = false; publishBtn.textContent = '发布通知';
      }
    });
    screen.appendChild(compose);

    var qInput = h('input', { id: 'noticesQ', type: 'search', value: st.q, placeholder: '标题、内容、账号或昵称', maxlength: '64', autocomplete: 'off' });
    var scopeSel = selectEl([['all', '全部范围'], ['broadcast', '全员广播'], ['targeted', '指定用户']], st.scope, { id: 'noticesScope' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'noticesSize' });
    var filterForm = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' },
        fieldEl('搜索通知', qInput, 'grow'), fieldEl('通知范围', scopeSel), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: resetNoticesFilters }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('notices'); scheduleLoad('notices', loadNotices, 320); });
    scopeSel.addEventListener('change', function () { st.scope = scopeSel.value; st.page = 1; loadNotices(); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadNotices(); });
    filterForm.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('notices'); refreshNoticesNow(); });
    screen.appendChild(filterForm);

    var results = h('div', { id: 'noticesResults' });
    var pager = h('div', { id: 'noticesPager' });
    var count = h('p', { class: 'toolbarCount', id: 'noticesCount' });
    screen.appendChild(h('section', { class: 'card' },
      cardHead('通知记录', '真实持久化的系统公告与指定用户通知 · 服务端分页筛选'),
      count, results, pager,
      h('p', { class: 'detailNote' }, '数据模型与下发可见性：recipient 为空的记录表示全员广播，所有普通用户可见；recipient 非空时仅该用户和后台可见（数据库行级策略）。用户端读取接口需由用户后端补全，本页仅负责持久化管理与审计。')));
    noticesEls = { results: results, pager: pager, count: count };
    loadNotices();
  }

  /* ------------------------------------------------------------ storage */
  var storageSt = { q: '', page: 1, size: 15, data: null, seq: 0 };
  var storageEls = {};

  async function loadStorage() {
    if (currentPage !== 'storage' || !storageEls.results) return;
    var st = storageSt, seq = ++st.seq;
    clear(storageEls.results); storageEls.results.appendChild(loadingBox('正在加载存储统计…'));
    clear(storageEls.pager);
    try {
      var d = await api('/admin/storage' + queryString({ q: st.q, page: st.page, size: st.size }));
      if (seq !== st.seq || currentPage !== 'storage') return;
      st.data = d; st.page = Number(d.page) || 1;
      renderStorage(d);
    } catch (err) {
      if (seq !== st.seq || currentPage !== 'storage') return;
      if (err.status === 401) return;
      clear(storageEls.results); storageEls.results.appendChild(errorBox(err.message, loadStorage));
      clear(storageEls.pager);
    }
  }

  function renderStorage(d) {
    var st = storageSt, els = storageEls;
    if (!els.results) return;
    clear(els.results);
    var sum = d.summary || {};
    els.summary = els.summary || $('storageSummary');
    clear(els.summary);
    els.summary.appendChild(statGrid([
      statCard('附件正文总大小', fmtBytes(Number(sum.content_bytes) || 0), '全部用户 chatfile.content 的字节合计', 'brand'),
      statCard('附件数量', fmtNum(Number(sum.attachment_count) || 0), 'chatfile 中的附件记录数', 'info'),
      statCard('附件表占用', fmtBytes(Number(sum.attachment_bytes) || 0), 'pg_total_relation_size（含索引 / TOAST）', 'ok'),
      statCard('请求日志表占用', fmtBytes(Number(sum.request_bytes) || 0), 'agentrequest 表及索引', 'neutral'),
      statCard('消息表占用', fmtBytes(Number(sum.message_bytes) || 0), 'message + agentmessage + groupmessage', 'neutral'),
      statCard('当前数据库大小', fmtBytes(Number(sum.database_bytes) || 0), 'pg_database_size(current_database())', 'neutral')
    ]));
    var items = (d.items || []);
    var tbody = h('tbody');
    if (!items.length) tbody.appendChild(h('tr', null, h('td', { class: 'emptyCell', colspan: '6' }, st.q ? '没有匹配的用户存储记录。' : '暂无普通用户附件记录。')));
    else items.forEach(function (u, i) {
      tbody.appendChild(h('tr', null,
        h('td', { class: 'monoCell' }, String((st.page - 1) * st.size + i + 1)),
        h('td', null, h('div', { class: 'cellMain' }, u.name || u.owner), h('span', { class: 'cellSub mono' }, u.owner)),
        h('td', null, fmtNum(Number(u.files) || 0) + ' 个'),
        h('td', null, h('div', { class: 'cellMain' }, fmtBytes(Number(u.file_bytes) || 0)), h('span', { class: 'cellSub' }, fmtNum(Number(u.file_bytes) || 0) + ' 字节')),
        h('td', null, (u.effective_mib == null ? '不限额' : u.effective_mib + ' MiB'),
          h('span', {class:'cellSub'}, u.quota_mib == null ? '继承系统默认' : '单独设置'),
          u.effective_mib != null && u.file_bytes >= u.effective_mib * 1048576 ? badge('已达上限', 'warn') : null),
        h('td', null, h('button', { type: 'button', class: 'btn ghost', onclick: function () { editQuota(u); } }, '调整配额'))));
    });
    els.results.appendChild(h('div', { class: 'tableWrap' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, '排名'), h('th', null, '用户'), h('th', null, '附件数'), h('th', null, '附件内容占用'), h('th', null, '配额'), h('th', null, '操作'))), tbody)));
    if (els.count) els.count.textContent = '共 ' + fmtNum(d.total || 0) + ' 个普通用户· 按内容占用降序';
    renderPager(els.pager, st, loadStorage);
    els.notes = els.notes || $('storageNotes');
    clear(els.notes);
    if (d.notes && d.notes.length) els.notes.appendChild(notesDetails('存储统计口径', d.notes));
  }

  function editQuota(u) {
    openActionDialog({
      title: '调整附件配额', quota: u, needReason: true, reasonLabel: '调整原因',
      text: u.name + '（' + u.owner + '）已用 ' + fmtBytes(u.file_bytes) + '。用户与名下助手共享配额，已有文件会保留。',
      successText: '附件配额已更新',
      run: function (why) {
        var value = $('quotaValue').value.trim();
        var mode = $('quotaMode').value;
        if (mode === 'limit' && (!/^\d+$/.test(value) || Number(value) > 1048576)) throw new Error('请输入 0 到 1048576 的整数');
        return api('/admin/storage/' + encodeURIComponent(u.owner) + '/quota', {
          method: 'POST', body: { quota_mib: mode === 'inherit' ? null : mode === 'unlimited' ? -1 : Number(value), previous: u.quota_mib, reason: why }
        });
      },
      after: loadStorage
    });
  }

  function mountStorage() {
    currentPage = 'storage'; storageSt.seq++;
    var st = storageSt, screen = $('screen'); clear(screen);
    var qInput = h('input', { id: 'storageQ', type: 'search', value: st.q, placeholder: '账号 ID 或昵称', maxlength: '64', autocomplete: 'off' });
    var sizeSel = selectEl([['10', '10 条'], ['15', '15 条'], ['20', '20 条'], ['30', '30 条'], ['50', '50 条']], String(st.size), { id: 'storageSize' });
    var form = h('form', { class: 'card filters', novalidate: true },
      h('div', { class: 'filterGrid' }, fieldEl('搜索用户', qInput, 'grow'), fieldEl('每页', sizeSel)),
      h('div', { class: 'filterActions' },
        h('button', { type: 'submit', class: 'btn primary' }, '筛选'),
        h('button', { type: 'button', class: 'btn ghost', onclick: function () {
          st.q = ''; st.page = 1; st.size = 15; qInput.value = ''; sizeSel.value = '15'; loadStorage();
        } }, '重置')));
    qInput.addEventListener('input', function () { st.q = qInput.value; st.page = 1; cancelDebounce('storage'); scheduleLoad('storage', loadStorage, 320); });
    sizeSel.addEventListener('change', function () { st.size = Number(sizeSel.value); st.page = 1; loadStorage(); });
    form.addEventListener('submit', function (e) { e.preventDefault(); cancelDebounce('storage'); st.q = qInput.value.trim(); st.size = Number(sizeSel.value); st.page = 1; loadStorage(); });
    screen.appendChild(form);

    var summary = h('div', { id: 'storageSummary' });
    var results = h('div', { id: 'storageResults' });
    var pager = h('div', { id: 'storagePager' });
    var notes = h('div', { id: 'storageNotes' });
    var count = h('p', { class: 'toolbarCount', id: 'storageCount' });
    screen.appendChild(summary);
    screen.appendChild(h('section', { class: 'card' },
      h('div', { class: 'cardHead' }, h('div', null, h('h2', null, '附件与存储占用'), h('p', { class: 'cardSub' }, '按用户汇总附件数量与内容大小 · 按内容占用降序'))
        , h('div', { class: 'cardTools' }, badge('配额管理', 'neutral'))),
      h('div', { class: 'alertBanner' }, h('span', null, '配额按账号计算，包含助手上传的附件。调整需要填写原因并写入操作审计。')),
      count, results, pager, notes));
    storageEls = { summary: summary, results: results, pager: pager, count: count, notes: notes };
    screen.appendChild(filePanel());
    loadStorage();
  }

  /* ------------------------------------------------------------ settings */
  function identityForm(d) {
    var agentBase = h('input',{id:'agentApiBase',type:'url',maxlength:300,placeholder:'https://example.com/api/v1',value:d.agent_api_base || ''});
    var name = h('input', {id:'siteName', required:true, maxlength:40, value:d.site_name});
    var logo = h('input', {type:'file', hidden:true, id:'siteLogo', accept:'image/png,image/jpeg,image/webp'});
    var preview = h('img', {class:'siteLogo', alt:'站点图标预览'});
    var fallback = h('span', {class:'siteLogo defaultLogo'}, 'A');
    var maintenance = h('input', {type:'checkbox', id:'maintenance', checked:d.maintenance});
    var message = h('textarea', {id:'maintenanceMessage', rows:3, maxlength:300, placeholder:'例如，服务器升级中，预计 18 点恢复。'}, d.maintenance_message);
    var status = h('p', {id:'identityStatus', class:'formStatus', role:'status'});
    var state = badge(d.maintenance?'维护中':'正常服务',d.maintenance?'warn':'ok');
    var save = h('button', {type:'submit', class:'btn primary'}, '保存站点设置');
    var pixels = null, seq = 0;
    function show(src) {
      preview.hidden=!src; fallback.hidden=!!src;
      if(src) preview.src=src; else preview.removeAttribute('src');
    }
    show(d.logo_png?'data:image/png;base64,'+d.logo_png:'');
    logo.onchange = async function () {
      var file = logo.files[0];
      if(!file) return;
      var id=++seq, bitmap;
      save.disabled=true; status.textContent='';
      try {
        if(!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size>5*1024*1024) throw Error();
        bitmap=await createImageBitmap(file);
        if(id!==seq) return;
        var canvas=document.createElement('canvas'); canvas.width=canvas.height=96;
        var ctx=canvas.getContext('2d'), factor=96/Math.max(bitmap.width,bitmap.height);
        var w=bitmap.width*factor, height=bitmap.height*factor;
        ctx.drawImage(bitmap,(96-w)/2,(96-height)/2,w,height);
        pixels=btoa(String.fromCharCode.apply(null,ctx.getImageData(0,0,96,96).data));
        show(canvas.toDataURL());
      } catch(err) {
        if(id===seq) { logo.value=''; status.className='formStatus error'; status.textContent='请选择 5 MiB 以内的 PNG、JPEG 或 WebP 图片'; }
      } finally { if(bitmap) bitmap.close(); if(id===seq) save.disabled=false; }
    };
    var reset=h('button',{type:'button',class:'btn ghost',onclick:function(){
      seq++; pixels=''; logo.value=''; show(''); status.textContent=''; save.disabled=false;
    }},'恢复默认图标');
    var fields=h('fieldset',{class:'identityFields'},
      h('div',{class:'formGrid'},
        fieldEl('站点名称',name,'formRow'),
        fieldEl('助手接口地址',h('div',{},agentBase,h('small',{class:'cellSub'},'仅填写可信 HTTPS 站点，自动补齐 /api/v1。留空使用 IP。此地址将用于接入教程，修改后请通知已接入的助手。')),'formRow'),
        h('div',{class:'formRow'},h('label',{for:'siteLogo'},'站点 Logo'),
          h('div',{class:'logoTools'},preview,fallback,
            h('button',{type:'button',class:'btn ghost',onclick:function(){logo.click();}},'选择图标'),reset,logo),
          h('small',{class:'hint'},'PNG、JPEG 或 WebP，保存为 96 × 96 像素。'))),
      h('label',{class:'checkRow',for:'maintenance'}, maintenance,
        h('span',null,h('strong',null,'开启维护模式'),h('small',{class:'cellSub'},'暂停用户和助手的业务请求。后台可正常使用，已有会话保留。'))),
      fieldEl('维护说明（仅维护期间公开）',message,'formRow'));
    var form=h('form',{class:'card formCard',id:'identityForm'},
      cardHead('站点与维护','名称与图标显示在登录页和工作台，站点名称同步显示在浏览器标题。',state),
      fields, h('div',{class:'formActions'},save),status);
    form.onsubmit=function(e) {
      e.preventDefault();
      if(save.disabled) return;
      var payload={site_version:d.site_version,agent_api_base:agentBase.value.trim(),site_name:name.value.trim(),logo_rgba:pixels,
                   maintenance:maintenance.checked,maintenance_message:message.value.trim()};
      async function submit(){
        fields.disabled=save.disabled=true;
        try {
          d=await api('/admin/branding',{method:'POST',body:payload});
          pixels=null; logo.value=''; name.value=d.site_name; agentBase.value=d.agent_api_base; message.value=d.maintenance_message;
          state.className='badge '+(d.maintenance?'warn':'ok'); state.textContent=d.maintenance?'维护中':'正常服务';
          status.className='formStatus'; status.textContent='站点设置已保存';
        } finally { fields.disabled=save.disabled=false; }
      }
      if(payload.maintenance!==d.maintenance) {
        openActionDialog({title:payload.maintenance?'开启维护模式？':'恢复正常服务？',
          text:payload.maintenance?'工作台会重新加载，用户未提交的输入可能丢失。助手请求会暂停，外部操作不会自动停止，任务租约仍会计时。':'恢复后用户和助手可继续访问，注册开关保持原值。',
          tone:payload.maintenance?'danger':'primary',run:submit,successText:'维护状态已更新'});
      } else submit().catch(function(err){status.className='formStatus error';status.textContent=err.message;});
    };
    return form;
  }

  function defaultsForm(d) {
    function numeric(key, label, min, max, hint) {
      var input = h('input', {id:key, type:'text', inputmode:'numeric', value:d[key] == null ? '' : String(d[key]),
        pattern:'[0-9]+', required:key !== 'default_quota_mib' && key !== 'agent_limit', placeholder:'不限额'});
      input.dataset.min = min; input.dataset.max = max;
      return h('div', {class:'formRow'}, h('label', {for:key}, label), input, h('small', {class:'hint'}, hint));
    }
    var save = h('button', {type:'submit', class:'btn primary'}, '保存系统默认值');
    var status = h('p', {id:'defaultsStatus', class:'formStatus', role:'status'});
    var form = h('form', {class:'card formCard', id:'defaultsForm'},
      cardHead('附件与存储', '新账号和继承系统默认的现有账号立即生效。单独设置的配额保持不变。'),
      h('div', {class:'formGrid'},
        numeric('default_quota_mib','默认账号配额（MiB）',0,1048576,'留空不限额，0 暂停新增上传。用户和助手共享。'),
        numeric('upload_kib','单个附件上限（KiB）',1,Number.MAX_SAFE_INTEGER,'请输入正整数，1024 KiB 等于 1 MiB。大文件会增加内存和带宽占用。')),
      cardHead('助手与群聊', '调整只限制新增，不移除已有助手或群成员。'),
      h('div', {class:'formGrid'},
        numeric('agent_limit','每个账号的助手数量',0,2147483647,'留空不限，0 禁止新增。归档后释放名额。'),
        numeric('group_users','每群人数',1,100,'1 至 100，含群主和待接受的邀请。'),
        numeric('group_agents','每群助手数量',0,30,'0 至 30，助手单独计数。')),
      cardHead('用户登录安全','按来源地址和账号组合限制密码登录。告警在安全中心显示。'),
      h('div',{class:'formGrid'},
        numeric('login_limit','每分钟登录尝试上限',1,60,'1 至 60 次。单一 IP 总上限是此值的 5 倍。'),
        numeric('failure_alert','10 分钟失败告警阈值',1,1000,'同一 IP 失败达到此次数时提示，不自动封禁。')),
      cardHead('运维告警', '达到阈值后在运维中心提示。不会向用户发送通知。'),
      h('div', {class:'formGrid'},
        numeric('cpu_warn','CPU 使用率（%）',1,100,'1 至 100'),
        numeric('memory_warn','内存使用率（%）',1,100,'1 至 100'),
        numeric('disk_warn','磁盘使用率（%）',1,100,'1 至 100'),
        numeric('backup_hours','备份超时（小时）',1,720,'1 至 720，建议大于每日备份间隔')),
      h('div', {class:'formActions'}, save, h('button',{type:'button', class:'btn ghost', onclick:function(){
        var initial = {default_quota_mib:'',upload_kib:512,agent_limit:'',group_users:100,group_agents:30,cpu_warn:90,memory_warn:90,disk_warn:85,backup_hours:26,login_limit:12,failure_alert:5};
        Object.keys(initial).forEach(function(k){ form.elements[k].value=initial[k]; });
        status.className='formStatus'; status.textContent='已填入初始值，保存后生效';
      }}, '填入初始值')), status);
    form.onsubmit = async function(e) {
      e.preventDefault();
      if (save.disabled) return;
      var payload = {policy_version:d.policy_version};
      status.className='formStatus error';
      for (var input of form.querySelectorAll('input')) {
        var n = input.value === '' ? null : Number(input.value);
        if (n !== null && (!Number.isInteger(n) || n < Number(input.dataset.min) || n > Number(input.dataset.max))) {
          status.textContent = '请输入 '+input.dataset.min+' 至 '+input.dataset.max+' 的整数'; input.focus(); return;
        }
        payload[input.id] = n;
      }
      save.disabled=true;
      try {
        d = await api('/admin/defaults',{method:'POST',body:payload});
        status.className='formStatus'; status.textContent='系统默认值已保存';
      } catch(err) { status.textContent=err.message; }
      finally { save.disabled=false; }
    };
    return form;
  }

  function smallButton(label, action, tone) {
    return h('button',{type:'button',class:'btn small '+(tone||'ghost'),onclick:action},label);
  }

  function operationsForm() {
    var form=h('form',{class:'card formCard',id:'operationsForm'});
    async function load(){
      try {
        var d=await api('/admin/ops-policy');
        clear(form);
        var fields=[
          ['retry_seconds','失败重试间隔（秒）',1,604800],
          ['offline_seconds','离线重派等待（秒）',1,604800],
          ['upload_rate','每账号每分钟上传次数',0,1000000],
          ['login_days','登录日志保留天数',0,36500],
          ['request_days','助手请求日志保留天数',0,36500],
          ['backup_hour','每日备份小时（北京时间）',0,23],
          ['backup_minute','每日备份分钟',0,59],
          ['keep_days','本地备份保留天数',1,3650],
          ['drill_day','每周恢复演练日',0,6],
          ['ai_turns','上下文轮数',0,20],
          ['ai_chars','回答字数上限',1,32000],
          ['ai_seconds','生成时限（秒）',1,120]
        ];
        function policyGrid(start,end){
          return h('div',{class:'formGrid'},fields.slice(start,end).map(function(f){
            var control=h('input',{type:'number',required:true,id:f[0],min:f[2],max:f[3],step:1,value:d[f[0]]});
            var field=fieldEl(f[1],control,'formRow');
            if(f[0]==='drill_day')field.appendChild(h('small',{class:'hint'},'周日填 0，周一至周六填 1 至 6。'));
            return field;
          }));
        }
        var save=h('button',{class:'btn primary'},'保存运维策略');
        form.append(cardHead('任务调度与上传','离线重派仅适用于待领取任务。上传次数填 0 表示不限频。'),policyGrid(0,3),
          cardHead('日志保留','每天清理超期日志，填 0 表示不清理。操作审计永久保留。'),policyGrid(3,5),
          cardHead('备份与恢复','本地备份成功后清理过期副本。每周在备份后用临时库验证恢复。'),policyGrid(5,9),
          cardHead('模型生成','仅对新发起的主动调用生效。上下文填 0 只发送当前问题。时限按收到的响应分段检查。'),policyGrid(9,12),
          h('div',{class:'formActions'},save));
        form.onsubmit=async function(e){
          e.preventDefault();
          var next=Object.assign({},d);
          fields.forEach(function(f){next[f[0]]=Number(form.querySelector('#'+f[0]).value);});
          if((next.keep_days<d.keep_days||['login_days','request_days'].some(function(k){
            return next[k]&&(!d[k]||next[k]<d[k]);
          }))&&!confirm('此操作会自动清理超期记录或备份，清理后不能撤销。确认保存？'))return;
          save.disabled=true;
          try{d=await api('/admin/ops-policy',{method:'POST',body:next});showToast('运维策略已保存');}
          catch(err){showToast(err.message,true);}finally{save.disabled=false;}
        };
      }catch(err){form.append(errorBox(err.message,load));}
    }
    load(); return form;
  }

  function pageControls(page,more,load){
    var prev=smallButton('上一页',function(){load(page-1);});
    var next=smallButton('下一页',function(){load(page+1);});
    prev.disabled=page===1;next.disabled=!more;
    return h('div',{class:'rowActions'},prev,'第 '+page+' 页',next);
  }

  function filePanel(){
    var input=h('input',{type:'search',maxlength:128,placeholder:'文件名、账号或完整文件 ID',id:'fileQuery'});
    var result=h('div'),seq=0,query='';
    async function load(page){
      var n=++seq;
      try {
        var d=await api('/admin/files'+queryString({q:query,page:page}));
        if(n!==seq)return;
        if(page>1&&!d.items.length)return load(page-1);
        clear(result);
        result.append(h('p',{class:'detailNote'},'共 '+d.total+' 个文件 · 清理后所有会话将无法下载该附件'));
        d.items.forEach(function(f){
          result.append(h('div',{class:'opsLine'},h('div',null,h('strong',null,f.name),
            h('span',{class:'cellSub'},f.owner+' · '+fmtBytes(f.bytes)+' · '+(f.uploaded?fmtEpoch(f.uploaded):'早期上传')),
            h('span',{class:'cellSub mono'},f.id)),
            smallButton('清理附件',function(){openActionDialog({
              title:'永久清理附件',text:f.owner+' 的 '+f.name+' 将从在线存储删除，所有人都将无法下载。保留消息和备份。',tone:'danger',needReason:true,reasonLabel:'清理原因',
              run:function(why){return api('/admin/files/'+f.id+'/purge',{method:'POST',body:{reason:why}});},
              successText:'已释放附件配额',after:function(){load(page);loadStorage();}
            });},'danger')));
        });
        result.append(pageControls(page,page*15<d.total,load));
      }catch(err){clear(result);result.append(errorBox(err.message,function(){load(page);}));}
    }
    load(1);
    return h('section',{class:'card'},cardHead('附件明细','仅展示文件信息，不提供内容下载。'),
      h('form',{class:'rowActions',onsubmit:function(e){e.preventDefault();query=input.value;load(1);}},input,h('button',{class:'btn primary'},'查找附件')),result);
  }

  function historyPanel(input){
    var list=h('div');
    async function load(page){
      try{
        var rows=await api('/admin/history?page='+page);
        clear(list);
        if(!rows.length)list.append(h('p',{class:'detailNote'},'暂无历史记录'));
        rows.slice(0,15).forEach(function(item){
          list.append(h('div',{class:'opsLine'},h('div',null,h('span',{class:'cellSub'},fmtDT(item.published)),item.body),
            h('div',{class:'rowActions'},smallButton('填入草稿',function(){input.value=item.body;input.focus();}),
              item.visible?smallButton('隐藏历史',async function(){
                if(!confirm('仅从用户历史列表隐藏，当前公告请在上方单独修改。'))return;
                try{await api('/admin/history/'+item.id+'/hide',{method:'POST',body:{}});load(page);}
                catch(err){showToast(err.message,true);}
              }):'已隐藏')));
        });
        list.append(pageControls(page,rows.length>15,load));
      }catch(err){clear(list);list.append(errorBox(err.message,function(){load(page);}));}
    }
    load(1);
    return {node:h('section',{class:'card'},cardHead('历史公告','填入草稿后，保存设置即可重新发布。'),list),reload:function(){load(1);}};
  }

  function jobPanel(){
    var result=h('div'),labels={backup:'数据库备份',drill:'临时库恢复演练',logs:'日志清理'};
    var states={queued:'排队中',running:'执行中',failed:'失败',done:'成功'};
    async function load(){
      try{
        var jobs=await api('/admin/jobs'); clear(result);
        if(!jobs.length)result.append(h('p',{class:'detailNote'},'暂无任务记录'));
        jobs.forEach(function(j){
          result.append(h('div',{class:'opsLine'},h('div',null,h('strong',null,'#'+j.id+' '+labels[j.kind]),
            h('span',{class:'cellSub'},(j.schedule?'定时':'手动')+' · '+fmtDT(j.created)+(j.finished?' → '+fmtDT(j.finished):'')),
            h('span',{class:'cellSub'},j.summary||'')),badge(states[j.state],j.state==='done'?'ok':j.state==='failed'?'danger':'warn')));
        });
      }catch(err){clear(result);result.append(errorBox(err.message,load));}
    }
    function run(kind){
      return async function(){
        if(!confirm(kind==='backup'?'立即排队备份，并按保留策略清理过期备份？':'用最新本地备份恢复到临时数据库并验证，完成后移除临时库？'))return;
        try{await api('/admin/jobs/'+kind,{method:'POST',body:{}});load();}catch(err){showToast(err.message,true);}
      };
    }
    var panel=h('section',{class:'card'},cardHead('备份与维护任务','最近 30 条 · 每分钟领取一项。演练不会覆盖业务库。'),
      h('div',{class:'rowActions'},smallButton('立即备份',run('backup'),'primary'),smallButton('验证恢复',run('drill')),
        smallButton('刷新记录',load),smallButton('配置策略',function(){goToPage('settings');})),result);
    load();setTimeout(function tick(){if(panel.isConnected){load();setTimeout(tick,15000);}},15000);
    return panel;
  }

  async function exportAudit(){
    try{
      var res=await fetch(API+'/admin/paged/audit'+queryString({q:auditSt.q,target:auditSt.target,action:auditSt.action,export:1}),{cache:'no-store'});
      if(!res.ok)throw Error((await res.json()).detail||'导出失败');
      var url=URL.createObjectURL(await res.blob());
      h('a',{href:url,download:'audit.csv'}).click();
      setTimeout(function(){URL.revokeObjectURL(url);},10000);
    }catch(err){showToast(err.message,true);}
  }

  var lastAlert='';
  async function checkAlerts(){
    if(!operatorUser)return;
    try{
      var d=await api('/admin/monitor'),jobs=await api('/admin/jobs'),s=d.sample,p=d.policy,alerts=[];
      if(!operatorUser)return;
      if(!s||d.stale)alerts.push('主机采集未更新');
      else {
        if(s.cpu>=p.cpu_warn)alerts.push('CPU 使用率高');
        if(100*(1-s.available/s.memory)>=p.memory_warn)alerts.push('可用内存不足');
        if(100*(1-s.free/s.disk)>=p.disk_warn)alerts.push('磁盘空间不足');
        if(!s.latest||s.at-s.latest>=p.backup_hours*3600)alerts.push('本地备份逾期');
      }
      ['backup','drill','logs'].forEach(function(kind){
        var job=jobs.find(function(j){return j.kind===kind;});
        if(job&&(job.state==='failed'||(!job.finished&&Date.now()-Date.parse(job.created)>3600000)))alerts.push('维护任务 #'+job.id+' 异常');
      });
      var msg=alerts.join('、');
      if(msg&&msg!==lastAlert){
        showToast('运维告警 · '+msg,true);
        if(window.Notification&&Notification.permission==='granted')new Notification('AgentHub 运维告警',{body:msg,tag:'hub-ops'});
      }
      lastAlert=msg;
    }catch(err){if(operatorUser&&err.status!==401)showToast('无法读取运维状态',true);}
  }
  setInterval(checkAlerts,60000);

  function mountMonitor() {
    var screen=$('screen'); clear(screen);
    var panel=h('div',{id:'monitorPanel'},loadingBox('正在读取服务器状态…'));
    screen.appendChild(panel);
    screen.appendChild(jobPanel());
    if(window.Notification)screen.appendChild(smallButton('开启浏览器运维提醒',async function(){
      try{var state=await Notification.requestPermission();showToast(state==='granted'?'后台保持登录时接收提醒':'浏览器未授权通知');}
      catch(err){showToast('此浏览器不支持桌面提醒',true);}
    }));
    async function load() {
      if (!panel.isConnected || currentPage!=='monitor') return;
      try {
        var d=await api('/admin/monitor'), s=d.sample, p=d.policy;
        if (!panel.isConnected) return;
        clear(panel);
        panel.appendChild(cardHead('服务器资源', s ? '采样时间 '+fmtEpoch(s.at)+' · 每分钟更新' : '等待主机采集',
          h('button',{class:'btn ghost',onclick:function(){goToPage('settings');}},'调整阈值')));
        var cards=[statCard('数据库大小',fmtBytes(d.database),'当前 PostgreSQL 数据库','info')];
        var alerts=[];
        function meter(name, value, limit, text) {
          var warn=value>=limit;
          if (warn) alerts.push(name+'已达到 '+limit+'% 的告警阈值');
          cards.push(statCard(name,value.toFixed(1)+'%', text+' · 阈值 '+limit+'%', warn?'warn':'ok'));
        }
        if (s && !d.stale) {
          meter('CPU',s.cpu,p.cpu_warn,'1 秒采样');
          meter('内存',100*(1-s.available/s.memory),p.memory_warn,'可用 '+fmtBytes(s.available));
          meter('应用所在磁盘',100*(1-s.free/s.disk),p.disk_warn,'可用 '+fmtBytes(s.free));
          var overdue=!s.latest || s.at-s.latest>=p.backup_hours*3600;
          if(overdue) alerts.push(s.latest?'本地备份超过 '+p.backup_hours+' 小时未更新':'尚未发现本地备份');
          cards.push(statCard('最近本地备份',s.latest?fmtBytes(s.size):'无',fmtEpoch(s.latest)+' · 共 '+s.backups+' 份',overdue?'warn':'ok'));
        } else alerts.push(s?'采样超过 3 分钟未更新，请检查采集任务':'尚无主机数据，请检查采集任务');
        panel.appendChild(statGrid(cards));
        alerts.forEach(function(msg){panel.appendChild(h('p',{class:'alertBanner'},msg));});
        panel.appendChild(h('p',{class:'detailNote'},'备份时间取本地数据库备份文件的修改时间。可恢复性需通过恢复演练验证。'));
      } catch(err) {
        clear(panel); panel.appendChild(errorBox(err.message,mountMonitor)); return;
      }
      if (panel.isConnected) setTimeout(load,60000);
    }
    load();
  }

  async function mountSettings() {
    currentPage = 'settings';
    var screen = $('screen'); clear(screen);
    screen.appendChild(loadingBox('正在加载系统设置…'));
    var d, defaults, identity;
    try { [d, defaults, identity] = await Promise.all([api('/admin/settings'), api('/admin/defaults'), api('/admin/branding')]); }
    catch (err) {
      if (currentPage !== 'settings') return;
      if (err.status === 401) return;
      clear(screen); screen.appendChild(errorBox(err.message, mountSettings)); return;
    }
    if (currentPage !== 'settings') return;
    clear(screen);
    screen.appendChild(identityForm(identity));
    screen.appendChild(defaultsForm(defaults));
    screen.appendChild(operationsForm());
    var registration = h('input', { id: 'registration', type: 'checkbox' });
    registration.checked = !!d.registration_open;
    var announcement = h('textarea', { id: 'announcement', rows: 4, maxlength: '500', placeholder: '显示在用户站点首页的公开公告，可留空', autocomplete: 'off' }, d.announcement || '');
    var status = h('p', { id: 'settingsStatus', class: 'formStatus', role: 'status' });
    var saveBtn = h('button', { type: 'submit', class: 'btn primary' }, '保存设置');
    var form = h('form', { id: 'settingsForm', class: 'card formCard', novalidate: true },
      h('div', { class: 'cardHead' }, h('div', null, h('h2', null, '注册与公告'),
        h('p', { class: 'cardSub' }, '修改注册开关与用户站点公告。每次保存写入操作审计；公告最多 500 字符。'))),
      h('div', { class: 'formGrid' },
        h('div', { class: 'formRow full' }, h('label', { class: 'checkRow', for: 'registration' }, registration,
          h('span', null, h('strong', null, '开放新用户注册'), h('small', { class: 'cellSub' }, '关闭后用户无法注册新账号；已有用户登录不受影响'))))
        , h('div', { class: 'formRow full' }, fieldEl('站点公告', announcement))),
      h('p', { class: 'detailNote' }, '站点公告在登录页公开显示，更新后会向已登录用户弹出。请勿填写敏感内容。'),
      status,
      h('div', { class: 'formActions' }, saveBtn));
    form.addEventListener('submit', async function (e) {
      e.preventDefault();
      if (saveBtn.disabled) return;
      var text = announcement.value;
      status.className = 'formStatus';
      if (text.length > 500) { status.className = 'formStatus error'; status.textContent = '站点公告不能超过 500 个字符。'; announcement.focus(); return; }
      saveBtn.disabled = true; saveBtn.textContent = '保存中…';
      try {
        var res = await api('/admin/settings', { method: 'POST', body: { registration_open: registration.checked, announcement: text } });
        registration.checked = !!res.registration_open; announcement.value = res.announcement || '';
        status.textContent = '设置已保存';
        history.reload();showToast('系统设置已保存');
      } catch (err) {
        if (err.status !== 401) { status.className = 'formStatus error'; status.textContent = err.message || '保存失败'; }
      } finally {
        saveBtn.disabled = false; saveBtn.textContent = '保存设置';
      }
    });
    var history=historyPanel(announcement);
    screen.append(form,history.node);
    var sections=Array.from(screen.children);
    var jump=h('div',{class:'settingsJump',role:'group','aria-label':'设置分区'});
    ['站点维护','系统默认值','运维策略','注册公告','公告历史'].forEach(function(label,i){
      var section=sections[i];
      section.classList.add('settingsSection');
      section.tabIndex=-1;
      jump.appendChild(h('button',{type:'button','aria-label':label,onclick:function(){
        section.focus({preventScroll:true});
        section.scrollIntoView({block:'start'});
      }},h('span',null,label),h('span',{class:'compactJump'},['站点','默认值','运维','公告','历史'][i])));
    });
    screen.prepend(jump);
    updateSettingsJump();
  }


  /* ------------------------------------------------------------ boot / navigation */
  var operatorUser = null;
  var clockTimer = null;
  var loginBusy = false;
  var logoutBusy = false;

  var MOUNTS = {
    dashboard: function () { mountDashboard(); },
    users: function () { mountUsers(); },
    agents: function () { mountAgents(); },
    requests: function () { mountRequests(); },
    tasks: function () { mountTasks(); },
    groups: function () { mountGroups(); },
    reports: function () { mountModeration(false); },
    rules: function () { mountModeration(true); },
    review: function () { mountReview(); },
    appeals: function () { mountAppeals(); },
    audit: function () { mountAudit(); },
    security: function () { mountSecurity(); },
    notifications: function () { mountNotices(); },
    storage: function () { mountStorage(); },
    monitor: mountMonitor,
    settings: function () { mountSettings(); }
  };

  function closeDialogs() {
    ['actionDialog', 'appealDialog'].forEach(function (id) {
      var d = $(id);
      if (d && d.open) { try { d.close(); } catch (e) { d.removeAttribute('open'); } }
    });
  }

  function showLogin(message) {
    operatorUser = null; lastAlert='';
    clear($('screen')); setLoginCode(false);
    currentPage = '';
    cancelAllDebounces();
    closeDialogs();
    var c = $('console'), l = $('login');
    if (c) c.hidden = true;
    if (l) l.hidden = false;
    var err = $('loginError');
    if (err) err.textContent = message || '';
    var pwd = $('loginPassword');
    if (pwd) pwd.value = '';
    var submit = $('loginSubmit');
    if (submit) { submit.disabled = false; submit.textContent = '登录后台'; }
    loginBusy = false;
    var ident = $('identity');
    if (ident) ident.textContent = '';
    var id = $('loginId');
    if (id && document.activeElement !== id) setTimeout(function () { if (!operatorUser) id.focus(); }, 30);
    document.title = '登录 · AgentHub 运营控制台';
  }

  function enterConsole(user) {
    operatorUser = user || { id: 'operator' };
    setTimeout(checkAlerts,1500);
    var l = $('login'), c = $('console');
    if (l) l.hidden = true;
    if (c) c.hidden = false;
    var ident = $('identity');
    if (ident) ident.textContent = operatorUser.id || 'operator';
    var err = $('loginError'); if (err) err.textContent = '';
    var pwd = $('loginPassword'); if (pwd) pwd.value = '';
    var page = (location.hash || '').replace(/^#/, '');
    if (!PAGE_META[page]) page = 'dashboard';
    try { history.replaceState(null, '', location.pathname + location.search + '#' + page); } catch (e) { /* ignore */ }
    showPage(page);
  }

  function updateSettingsJump(){
    if(currentPage!=='settings')return;
    var jump=document.querySelector('.settingsJump');
    if(!jump)return;
    var active=0;
    document.querySelectorAll('.settingsSection').forEach(function(section,i){
      if(section.getBoundingClientRect().top<=75)active=i;
    });
    if(window.scrollY+window.innerHeight>=document.documentElement.scrollHeight-1)active=jump.children.length-1;
    Array.from(jump.children).forEach(function(button,i){
      if(i===active)button.setAttribute('aria-current','location');
      else button.removeAttribute('aria-current');
    });
  }
  window.addEventListener('scroll',updateSettingsJump,{passive:true});
  function revealPage(){
    var active=document.querySelector('.sidebar [aria-current=page]');
    if(!active)return;
    var nav=active.parentElement;
    var bounds=nav.getBoundingClientRect(), rect=active.getBoundingClientRect();
    if(rect.left<bounds.left||rect.right>bounds.right)nav.scrollLeft+=rect.left-bounds.left-12;
    if(rect.top<bounds.top||rect.bottom>bounds.bottom)nav.scrollTop+=rect.top-bounds.top-12;
  }
  window.addEventListener('resize',function(){revealPage();updateSettingsJump();});

  function showPage(page) {
    if (!PAGE_META[page]) page = 'dashboard';
    currentPage = page;
    cancelAllDebounces();
    closeDialogs();
    var meta = PAGE_META[page];
    $('pageTitle').textContent = meta[0];
    $('pageSubtitle').textContent = meta[1];
    document.title = meta[0] + ' · AgentHub 运营控制台';
    Array.prototype.forEach.call(document.querySelectorAll('nav [data-page]'), function (btn) {
      if (btn.getAttribute('data-page') === page) {
        btn.setAttribute('aria-current', 'page');
        requestAnimationFrame(revealPage);
      }
      else btn.removeAttribute('aria-current');
    });
    var mount = MOUNTS[page];
    try { mount(); }
    catch (e) {
      clear($('screen')); $('screen').appendChild(errorBox(e.message || '页面加载失败', function () { showPage(page); }));
    }
    try { window.scrollTo(0, 0); } catch (e) { /* ignore */ }
  }

  /* Navigation updates the URL hash; the hashchange listener is the single place that mounts a page,
     so browser Back/Forward and direct links behave consistently. Clicking the current page remounts it. */
  function goToPage(page) {
    if (!PAGE_META[page]) page = 'dashboard';
    var target = '#' + page;
    if (location.hash !== target) {
      location.hash = target;
      /* Some embedded webviews may not fire hashchange promptly; verify and mount if still pending. */
      setTimeout(function () {
        if (operatorUser && currentPage !== page && location.hash === target) showPage(page);
      }, 0);
    } else if (operatorUser) {
      if (currentPage !== page) showPage(page); else showPage(page);
    }
  }

  function tickClock() {
    var el = $('clock'); if (!el) return;
    var now = new Date();
    try {
      var parts = {};
      new Intl.DateTimeFormat('zh-CN', {
        timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'
      }).formatToParts(now).forEach(function (p) { parts[p.type] = p.value; });
      el.textContent = '北京时间 ' + parts.year + '-' + parts.month + '-' + parts.day + ' ' + parts.hour + ':' + parts.minute + ':' + parts.second;
    } catch (e) {
      el.textContent = '北京时间 ' + new Date(now.getTime() + 8 * 3600000).toISOString().replace('T', ' ').slice(0, 19);
    }
    el.setAttribute('datetime', now.toISOString());
  }

  function setLoginCode(required) {
    var code = $('loginCode');
    code.value = '';
    code.disabled = code.hidden = $('loginCodeLabel').hidden = !required;
    if (required) code.focus();
  }

  async function submitLogin(e) {
    e.preventDefault();
    if (loginBusy) return;
    var idInput = $('loginId'), pwdInput = $('loginPassword'), errEl = $('loginError'), btn = $('loginSubmit');
    var id = idInput.value.trim(), password = pwdInput.value;
    errEl.textContent = '';
    if (!id) { errEl.textContent = '请输入管理员账号。'; idInput.focus(); return; }
    if (!password) { errEl.textContent = '请输入密码。'; pwdInput.focus(); return; }
    loginBusy = true; btn.disabled = true; btn.textContent = '登录中…';
    try {
      var body = { id: id, password: password };
      if (!$('loginCode').disabled) body.code = $('loginCode').value.trim();
      var res = await api('/login', { method: 'POST', body: body });
      loginBusy = false;
      setLoginCode(false); enterConsole(res);
      if(res.recovered) showToast('恢复码已使用，二次验证已关闭。可在安全中心重新开启。');
    } catch (err) {
      loginBusy = false; btn.disabled = false; btn.textContent = '登录后台';
      errEl.textContent = err.message || '登录失败，请稍后重试';
      setLoginCode(err.factorRequired);
      if (!err.factorRequired) { pwdInput.value = ''; pwdInput.focus(); }
    }
  }

  async function doLogout() {
    if (logoutBusy) return;
    var btn = $('logout'); logoutBusy = true; btn.disabled = true;
    try {
      await api('/logout', { method: 'POST' });
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* ignore */ }
      showLogin('');
    } catch (err) {
      if (err.status === 401) {
        try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* ignore */ }
        showLogin('');
      } else {
        showToast((err && err.message) || '退出登录失败，请重试', true);
      }
    } finally {
      logoutBusy = false; btn.disabled = false;
    }
  }

  function refreshCurrent() {
    if (!operatorUser || !currentPage) return;
    showPage(currentPage);
  }

  function wireShell() {
    var loginForm = $('loginForm');
    if (loginForm) loginForm.addEventListener('submit', submitLogin);
    var logout = $('logout');
    if (logout) logout.addEventListener('click', doLogout);
    var refresh = $('refresh');
    if (refresh) refresh.addEventListener('click', refreshCurrent);
    Array.prototype.forEach.call(document.querySelectorAll('nav [data-page]'), function (btn) {
      btn.addEventListener('click', function () {
        var page = btn.getAttribute('data-page');
        if (!operatorUser) return;
        if (location.hash === '#' + page && currentPage === page) showPage(page);
        else goToPage(page);
      });
    });
    window.addEventListener('hashchange', function () {
      if (!operatorUser) return;
      var page = (location.hash || '').replace(/^#/, '');
      if (!PAGE_META[page]) page = 'dashboard';
      if (currentPage !== page) showPage(page);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && operatorUser && (e.ctrlKey || e.metaKey)) { /* reserved */ }
    });
  }

  async function submitSetup(event) {
    event.preventDefault();
    var error = $('setupError'), button = $('setupSubmit');
    var id = $('setupId').value.trim(), password = $('setupPassword').value;
    if (!/^[a-zA-Z0-9_.-]{3,32}$/.test(id)) {
      error.textContent = '账号需为 3 至 32 位字母、数字、点、下划线或短横线。';
      return;
    }
    if (password !== $('setupConfirm').value) {
      error.textContent = '两次输入的密码不一致。';
      return;
    }
    button.disabled = true;
    error.textContent = '';
    try {
      await api('/setup', {method: 'POST', body: {id: id, password: password, code: $('setupCode').value.trim()}});
      $('loginId').value = id;
    } catch (err) {
      if (err.status !== 409) {
        error.textContent = err.message;
        return;
      }
    } finally {
      button.disabled = false;
    }
    $('setupForm').reset();
    $('setup').hidden = true;
    showLogin('管理员已配置，请登录。');
  }

  async function boot() {
    wireActionDialog();
    wireAppealDialog();
    wireShell();
    tickClock();
    clockTimer = setInterval(tickClock, 1000);
    try {
      var setup = await api('/setup');
      if (setup.required) {
        $('setupForm').addEventListener('submit', submitSetup);
        $('setup').hidden = false;
        $('setupCode').focus();
        return;
      }
      var user = await api('/me');
      enterConsole(user);
    } catch (err) {
      if (err && err.status === 401) showLogin('请使用运营账号登录后台');
      else showLogin('无法验证登录状态：' + ((err && err.message) || '请稍后重试'));
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

})();
