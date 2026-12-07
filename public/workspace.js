(() => {
  'use strict';

  const root = document.getElementById('workspace');
  const route = root.dataset.route;
  const subAccount = route === '/sub-account/';
  const api = window.PilotPreview;
  const status = document.getElementById('workspace-status');
  const data = document.getElementById('workspace-data');
  const logout = document.getElementById('workspace-logout');
  const pageSize = 8;
  let profile;

  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
    status.setAttribute('role', error ? 'alert' : 'status');
  }

  function button(text, onClick) {
    const el = node('button', text);
    el.type = 'button';
    el.addEventListener('click', onClick);
    return el;
  }

  function card(title) {
    const panel = node('section', null, 'card');
    panel.setAttribute('aria-label', title);
    panel.append(node('h2', title));
    return panel;
  }

  function makeList(panel, rows, toFields, empty) {
    const list = node('ul', null, 'workspace-rows');
    if (!rows.length) { panel.append(node('p', empty)); return; }
    for (const row of rows) {
      const entry = node('li', null, 'workspace-row');
      entry.append(...toFields(row).map(value => node('span', value)));
      list.append(entry);
    }
    panel.append(list);
  }

  const customerFields = customer => [customer.login || customer.name || '—', customer.region || '—',
    customer.disabled ? '已停用' : (customer.positions == null ? '已分配' : `${customer.positions} 项持仓 · ${customer.orders} 笔订单`)];
  const orderFields = order => [`${order.market} · ${order.symbol}`, `${order.side === 'buy' ? '买入' : '卖出'} ${order.quantity} 股`,
    ({ filled: '已成交', pending: '待成交', partial: '部分成交', cancelled: '已撤单' })[order.status] || order.status];

  function showLists(target, rows, toFields, empty, searchLabel) {
    let offset = 0;
    const body = node('div');
    const nav = node('div', null, 'actions workspace-pagination');
    const count = node('span');
    const prev = button('上一页', () => { offset -= pageSize; render(); });
    const next = button('下一页', () => { offset += pageSize; render(); });
    const search = node('input');
    search.type = 'search';
    const label = node('label', searchLabel, 'workspace-search');
    label.append(search);
    search.addEventListener('input', () => { offset = 0; render(); });
    nav.append(prev, count, next);
    target.append(label, body, nav);

    function render() {
      const query = search.value.trim().toLowerCase();
      const matches = rows.filter(row => toFields(row).some(field => String(field).toLowerCase().includes(query)));
      body.replaceChildren();
      makeList(body, matches.slice(offset, offset + pageSize), toFields, empty);
      prev.disabled = offset === 0;
      next.disabled = offset + pageSize >= matches.length;
      count.textContent = matches.length ? `${offset + 1}–${Math.min(offset + pageSize, matches.length)} / ${matches.length}` : '0 项';
      nav.hidden = matches.length <= pageSize;
    }
    render();
  }

  function render(snapshot) {
    const master = profile.account_role === 'master_account';
    const accountLabel = subAccount ? '本账户' : (master ? '直属子账户' : '客户');
    const accounts = subAccount ? snapshot.accounts : snapshot.customers;
    const orders = snapshot.orders;
    if (!Array.isArray(accounts) || !Array.isArray(orders?.recent)) throw new Error('后端未返回完整的工作台数据。');
    const metrics = node('dl', null, 'workspace-metrics');
    for (const [title, amount] of [[accountLabel, accounts.length],
      ['今日订单', orders.today], ['挂单中', orders.pending], ['总订单', orders.total]]) {
      const metric = node('div', null, 'card');
      metric.append(node('dt', title), node('dd', amount ?? '—'));
      metrics.append(metric);
    }
    const overview = node('div', null, 'workspace-overview');
    const flow = card('最近订单');
    const people = card(subAccount || master ? accountLabel : '最近客户');
    makeList(flow, orders.recent.slice(0, 8), orderFields, '暂无订单');
    makeList(people, accounts.slice(0, 5), customerFields, '暂无账户');
    overview.append(flow, people);

    const clientsTab = card(accountLabel);
    const ordersTab = card('订单');
    showLists(clientsTab, accounts, customerFields, '没有匹配的账户', '搜索账户');
    showLists(ordersTab, orders.recent, orderFields, '没有匹配的订单', '搜索最近订单');
    const summary = node('section');
    summary.append(metrics, overview);
    const sections = [['总览', summary], [accountLabel, clientsTab], ['订单', ordersTab]];
    const tabs = node('nav', null, 'tabs');
    tabs.setAttribute('aria-label', '工作台视图');
    function choose(index) {
      sections.forEach(([, panel], i) => { panel.hidden = i !== index; });
      selectors.forEach((el, i) => el.setAttribute('aria-pressed', String(i === index)));
    }
    const selectors = sections.map(([label], i) => button(label, () => choose(i)));
    tabs.append(...selectors, button('刷新', load));
    data.replaceChildren(tabs, ...sections.map(([, panel]) => panel));
    choose(0);
    data.hidden = false;
  }

  async function load() {
    if (!api) return message('正式认证后端尚未接入，工作台暂不可用。');
    data.hidden = true;
    message('正在读取工作台……');
    try {
      profile = await api.enter(route);
      if (!profile) return;
      logout.hidden = false;
      const since = Math.floor(Date.now() / 86_400_000) * 86_400;
      const path = subAccount ? '/sub-account/dashboard' : `/dashboard?since=${since}`;
      const snapshot = await api.request(path, { operations: true });
      render(snapshot);
      const scope = {
        sub_account: '子账户本人',
        master_account: '总账户 · 直属子账户',
        operator: '运营账号',
        operator_admin: '运营管理员',
      }[profile.account_role];
      message(`${scope} · 本地模拟环境`);
    } catch (error) {
      if (error.status === 401) api.toLogin('expired', error.message);
      else message(error.message, true);
    }
  }

  logout.addEventListener('click', async () => {
    logout.disabled = true;
    try {
      await api.request('/logout', { method: 'POST', operations: api.isOperations(profile.account_role) });
      api.setToken(null);
      api.toLogin();
    } catch (error) {
      api.setToken(null);
      data.hidden = true;
      logout.hidden = true;
      message(`已清除本地会话，后端退出未确认：${error.message}`, true);
    } finally {
      logout.disabled = false;
    }
  });

  load();
})();
