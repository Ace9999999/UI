(() => {
  'use strict';

  const get = id => document.getElementById(`pilot-${id}`);
  const api = window.PilotPreview;
  const market = get('market');
  const symbol = get('symbol');
  const interval = get('interval');
  const side = get('side');
  const kind = get('kind');
  const quantity = get('quantity');
  const price = get('price');
  const chart = get('chart');
  const login = get('login');
  const logout = get('logout');
  const retry = get('retry');
  const orderStatus = get('order-status');
  const orderStates = { filled: '已成交', pending: '待成交', partial: '部分成交', cancelled: '已撤单', rejected: '已拒绝', working: '待成交', cancel_pending: '撤单处理中' };
  const activityNames = { buy: '买入', sell: '卖出', freeze: '冻结', fill: '成交', cancel: '撤单解冻' };
  const cancellable = new Set(['pending', 'working', 'partial']);
  const currencyCodes = { US: 'USD', MX: 'MXN', RO: 'RON' };
  let profile;
  let groups = [];
  let marketLoading = false;
  let chartVersion = 0;
  let draft;
  let pending;
  let orderBusy = false;
  let historyVersion = 0;
  let historyOffset = 0;
  let fundingVersion = 0;
  let fundingCursor = null;
  let detailVersion = 0;
  let detailId;
  let accountRefresh = Promise.resolve();

  function message(node, text = '', error = false) {
    node.textContent = text;
    node.dataset.error = String(error);
    node.setAttribute('role', error ? 'alert' : 'status');
  }

  function money(amount, currency) {
    return amount == null ? '—' : `${(amount / 100).toLocaleString('zh-CN', {
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    })} ${currency}`;
  }

  function describePnl(node, amount, currency) {
    node.textContent = `${amount > 0 ? '+' : ''}${money(amount, currency)}`;
    node.dataset.amount = amount ?? '';
    node.dataset.currency = currency ?? '';
    node.dataset.sign = amount > 0 ? 'profit' : amount < 0 ? 'loss' : '';
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function record(title, description) {
    const row = element('article');
    row.className = 'record';
    const content = element('div');
    content.append(element('strong', title), element('p', description));
    row.append(content);
    return row;
  }

  function action(label, onClick) {
    const button = element('button', label);
    button.type = 'button';
    button.addEventListener('click', onClick);
    return button;
  }

  function replaceRecords(node, rows, empty) {
    node.replaceChildren(...(rows.length ? rows : [element('p', empty)]));
  }

  async function request(path, options) {
    try {
      return await api.request(path, options);
    } catch (error) {
      if (error.status === 401) {
        const expired = Boolean(api.token());
        api.setToken(null);
        login.hidden = false;
        logout.hidden = true;
        get('workspace').hidden = true;
        get('profile').textContent = '本地 API 联调';
        message(get('status'), error.message, true);
        syncTicket();
        if (expired) api.toLogin('expired', error.message);
      }
      throw error;
    }
  }

  const group = () => groups.find(item => item.code === market.value);
  const asset = () => group()?.assets.find(item => item.symbol === symbol.value);
  const orderStatusLabel = order => orderStates[order.status] || order.status;
  const orderSummary = order => `${order.side === 'buy' ? '买入' : '卖出'} · ${order.kind === 'limit' ? '限价' : '市价'} · ${orderStatusLabel(order)} · ${order.filled_qty}/${order.quantity} 股`;

  function syncTicket() {
    const limiting = kind.value === 'limit';
    get('price-field').hidden = !limiting;
    price.disabled = !limiting;
    get('order-fields').disabled = !api?.token() || !asset() || Boolean(draft || pending) || orderBusy || marketLoading;
    get('review-panel').hidden = !draft;
    get('confirm').disabled = orderBusy;
    get('discard').disabled = orderBusy;
    retry.hidden = !pending;
    retry.disabled = !api?.token() || orderBusy;
    market.disabled = !groups.length || orderBusy || marketLoading;
    symbol.disabled = !asset() || orderBusy || marketLoading;
    for (const row of get('market-list').querySelectorAll('button')) row.disabled = symbol.disabled;
    get('market-refresh').disabled = orderBusy || marketLoading || !api?.token();
  }

  function discardDraft() {
    draft = null;
    syncTicket();
  }

  function renderQuote() {
    const quote = asset();
    const unit = group()?.currency;
    get('quote').replaceChildren(...(quote ? [
      element('span', `最新价 ${money(quote.price, unit)}`),
      element('span', `买入参考价（Ask）${money(quote.ask, unit)}`),
      element('span', `卖出参考价（Bid）${money(quote.bid, unit)}`),
    ] : []));
    for (const button of get('market-list').querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(button.dataset.symbol === symbol.value));
    }
  }

  function showSymbol() {
    discardDraft();
    renderQuote();
    loadChart();
  }

  function selectSymbols(preferred) {
    const assets = group()?.assets || [];
    symbol.replaceChildren(...assets.map(item => new Option(`${item.symbol} · ${item.name}`, item.symbol)));
    if (assets.some(item => item.symbol === preferred)) symbol.value = preferred;
    const currency = group()?.currency;
    replaceRecords(get('market-list'), assets.map(item => {
      const row = action(`${item.symbol} · ${item.name}`, () => {
        symbol.value = item.symbol;
        showSymbol();
      });
      row.className = 'record quote-row';
      row.dataset.symbol = item.symbol;
      row.append(element('small', `最新 ${money(item.price, currency)} · 买入 ${money(item.ask, currency)} · 卖出 ${money(item.bid, currency)}`));
      return row;
    }), '当前行情不可用');
    renderQuote();
  }

  function drawCandles(candles) {
    const ctx = chart.getContext('2d');
    const bars = candles.slice(-60);
    const minimum = Math.min(...bars.map(bar => bar.low));
    const maximum = Math.max(...bars.map(bar => bar.high));
    const padding = 12;
    const scale = (chart.height - 2 * padding) / (maximum - minimum || 1);
    const xStep = (chart.width - 2 * padding) / bars.length;
    const y = value => chart.height - padding - (value - minimum) * scale;
    ctx.clearRect(0, 0, chart.width, chart.height);
    ctx.strokeStyle = '#263244';
    for (let line = 1; line <= 3; line += 1) {
      ctx.beginPath();
      ctx.moveTo(padding, chart.height * line / 4);
      ctx.lineTo(chart.width - padding, chart.height * line / 4);
      ctx.stroke();
    }
    bars.forEach((bar, index) => {
      const center = padding + (index + .5) * xStep;
      const color = bar.close >= bar.open ? '#70dfbe' : '#fa8588';
      ctx.strokeStyle = ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(center, y(bar.high));
      ctx.lineTo(center, y(bar.low));
      ctx.stroke();
      ctx.fillRect(center - xStep * .3, Math.min(y(bar.open), y(bar.close)), xStep * .6,
        Math.max(1, Math.abs(y(bar.open) - y(bar.close))));
    });
  }

  async function loadChart() {
    const version = ++chartVersion;
    chart.hidden = true;
    if (!asset()) return message(get('chart-status'), '等待行情');
    message(get('chart-status'), '正在加载模拟 K 线……');
    const path = `/chart/${market.value}/${encodeURIComponent(symbol.value)}?interval=${interval.value}`;
    try {
      const result = await request(path);
      if (version !== chartVersion) return;
      if (result.source !== 'demo_replay' || !result.candles?.length) throw new Error('本地 API 未返回模拟 K 线。');
      drawCandles(result.candles);
      chart.hidden = false;
      chart.dataset.candles = String(result.candles.length);
      const last = result.candles.at(-1);
      const label = `开 ${last.open} · 高 ${last.high} · 低 ${last.low} · 收 ${last.close} · ${group().currency}`;
      message(get('chart-status'), `${symbol.value} · ${result.candles.length} 根模拟 K 线 · ${label}`);
    } catch (error) {
      if (version === chartVersion) message(get('chart-status'), error.message, true);
    }
  }

  async function loadMarkets() {
    if (marketLoading) return;
    const lastMarket = market.value || 'US';
    const lastSymbol = symbol.value;
    marketLoading = true;
    syncTicket();
    try {
      const result = await request('/markets');
      if (result.source !== 'demo_replay') throw new Error('当前 API 未返回模拟行情，委托已停用。');
      groups = result.markets.filter(item => Object.hasOwn(currencyCodes, item.code));
      market.replaceChildren(...groups.map(item => new Option(`${item.code} · ${item.name}`, item.code)));
      if (groups.some(item => item.code === lastMarket)) market.value = lastMarket;
      selectSymbols(lastMarket === market.value ? lastSymbol : '');
      message(get('status'), '已连接本地模拟 API · 仅模拟数据');
      await loadChart();
    } catch (error) {
      groups = [];
      market.replaceChildren();
      selectSymbols('');
      await loadChart();
      message(get('status'), error.message, true);
    } finally {
      marketLoading = false;
      syncTicket();
    }
  }

  function renderPortfolio(snapshot) {
    const equity = get('equity');
    equity.textContent = money(snapshot.equity, snapshot.display_currency);
    equity.dataset.amount = snapshot.equity ?? '';
    equity.dataset.currency = snapshot.display_currency ?? '';
    describePnl(get('pnl'), snapshot.pnl, snapshot.display_currency);
    replaceRecords(get('wallets'), snapshot.wallets.map(wallet => {
      const row = record(`${wallet.market} · ${wallet.currency}`, `现金 ${money(wallet.cash, wallet.currency)} · 可用 ${money(wallet.available, wallet.currency)}`);
      Object.assign(row.dataset, { currency: wallet.currency, cash: wallet.cash, available: wallet.available });
      return row;
    }), '暂无余额数据');
    replaceRecords(get('positions'), snapshot.positions.map(position => {
      const currency = currencyCodes[position.market];
      const row = record(`${position.market} · ${position.symbol}`, `${position.quantity} 股 · 成本 ${money(position.cost, currency)} · 市值 ${money(position.value, currency)}`);
      Object.assign(row.dataset, { market: position.market, symbol: position.symbol, quantity: position.quantity });
      const pnl = element('strong');
      describePnl(pnl, position.pnl, currency);
      pnl.textContent = `盈亏 ${pnl.textContent}`;
      row.append(pnl);
      return row;
    }), '暂无持仓');
  }

  function clearPortfolio() {
    for (const node of [get('equity'), get('pnl')]) {
      node.textContent = '—';
      Object.assign(node.dataset, { amount: '', currency: '', sign: '' });
    }
    replaceRecords(get('wallets'), [], '当前余额不可用');
    replaceRecords(get('positions'), [], '当前持仓不可用');
  }

  async function loadFunding(cursor = null) {
    const version = ++fundingVersion;
    const more = get('funding-more');
    more.disabled = true;
    try {
      const result = await request(`/funding/transactions${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`);
      if (version !== fundingVersion) return;
      const rows = result.events.map(event => {
        const row = record(`${activityNames[event.event] || event.event} · ${event.currency}`,
          `现金变动 ${money(event.cash_delta, event.currency)} · 冻结变动 ${money(event.hold_delta, event.currency)} · ${event.reference}`);
        Object.assign(row.dataset, { reference: event.reference, event: event.event, cashDelta: event.cash_delta, holdDelta: event.hold_delta });
        return row;
      });
      if (cursor) get('funding').append(...rows);
      else replaceRecords(get('funding'), rows, '暂无资金流水');
      fundingCursor = result.next_cursor;
      more.hidden = !fundingCursor;
    } finally {
      if (version === fundingVersion) more.disabled = false;
    }
  }

  function renderOrderDetail(order) {
    const panel = get('order-detail');
    const currency = currencyCodes[order.market];
    panel.hidden = false;
    panel.replaceChildren(element('h2', '订单详情'), element('strong', `${order.market} · ${order.symbol}`),
      element('p', orderSummary(order)), element('p', `委托号 ${order.id}`),
      element('p', `成交价 ${money(order.fill_price, currency)} · 限价 ${money(order.limit_price, currency)}`));
    Object.assign(panel.dataset, { orderId: order.id, status: order.status, fillPrice: order.fill_price ?? '' });
    if (order.reason) panel.append(element('p', `状态原因 ${order.reason}`));
    if (cancellable.has(order.status)) panel.append(action('撤销委托', event => cancelOrder(order.id, event.currentTarget)));
  }

  async function showDetail(id) {
    const version = ++detailVersion;
    detailId = id;
    if (get('order-detail').dataset.orderId !== id) get('order-detail').hidden = true;
    try {
      const order = await request(`/orders/${encodeURIComponent(id)}`);
      if (version === detailVersion) {
        renderOrderDetail(order);
        message(get('history-status'), '');
      }
    } catch (error) {
      if (version === detailVersion) {
        get('order-detail').hidden = true;
        message(get('history-status'), error.message, true);
      }
    }
  }

  async function loadOrders(offset = 0) {
    const version = ++historyVersion;
    const prev = get('orders-prev');
    const next = get('orders-next');
    const current = [prev.disabled, next.disabled];
    prev.disabled = next.disabled = true;
    try {
      const result = await request(`/orders/history?route=local&offset=${offset}`);
      if (version !== historyVersion) return;
      historyOffset = offset;
      replaceRecords(get('order-list'), result.items.map(order => {
        const row = record(`${order.market} · ${order.symbol}`, orderSummary(order));
        Object.assign(row.dataset, { orderId: order.id, status: order.status });
        row.append(action('查看详情', () => showDetail(order.id)));
        return row;
      }), '暂无订单');
      prev.disabled = offset === 0;
      next.disabled = result.next_offset == null;
    } catch (error) {
      if (version === historyVersion) {
        [prev.disabled, next.disabled] = current;
        message(get('history-status'), error.message, true);
      }
    }
  }

  function refreshAccount(options) {
    const next = accountRefresh.then(() => loadAccount(options));
    accountRefresh = next.catch(() => {});
    return next;
  }

  async function loadAccount({ orders = false } = {}) {
    const refresh = get('account-refresh');
    refresh.disabled = true;
    const status = get('account-status');
    const errors = [];
    try {
      try { renderPortfolio(await request('/portfolio?route=local')); }
      catch (error) {
        clearPortfolio();
        errors.push(`持仓、余额和盈亏：${error.message}`);
      }
      const fundingLoad = loadFunding().catch(error => {
        fundingCursor = null;
        get('funding-more').hidden = true;
        replaceRecords(get('funding'), [], '当前资金流水不可用');
        errors.push(`资金流水：${error.message}`);
      });
      await Promise.all([fundingLoad, orders && loadOrders()]);
      message(status, errors.join(' · '), errors.length > 0);
    } finally {
      refresh.disabled = false;
    }
  }

  function rememberOrder(body) {
    pending = body;
    const key = `trading.pilot.pending.${profile.id}`;
    if (body) sessionStorage.setItem(key, JSON.stringify(body));
    else sessionStorage.removeItem(key);
  }

  function createOrderBody() {
    const body = { id: crypto.randomUUID(), route: 'local', market: market.value,
      symbol: symbol.value, side: side.value, kind: kind.value, quantity: Number(quantity.value) };
    if (body.kind !== 'limit') return body;
    const amount = price.value.trim();
    if (!/^\d+(?:\.\d{1,2})?$/.test(amount) || Number(amount) <= 0 || Number(amount) > 1_000_000) {
      throw new Error('请输入有效限价，最多两位小数。');
    }
    body.limit_price = Math.round(Number(amount) * 100);
    return body;
  }

  async function previewOrder(event) {
    event.preventDefault();
    if (orderBusy || marketLoading || pending || draft || !asset()) return;
    orderBusy = true;
    syncTicket();
    message(orderStatus, '正在准备模拟委托……');
    try {
      const body = createOrderBody();
      const buy = body.side === 'buy';
      const currency = group().currency;
      const quote = buy && profile.auto_fx ? await request('/orders/quote', { method: 'POST', body }) : null;
      if (quote) body.funding_quote_id = quote.quote_id;
      const reference = quote?.price ?? body.limit_price ?? (buy ? asset().ask : asset().bid);
      const estimate = quote?.total ?? reference * body.quantity;
      get('review-text').textContent = `${body.market} · ${body.symbol} · ${buy ? '买入' : '卖出'} ${body.quantity} 股 · ${body.kind === 'limit' ? '限价' : '参考价'} ${money(reference, currency)} · 预估 ${money(estimate, currency)}`;
      draft = body;
      message(orderStatus);
    } catch (error) {
      message(orderStatus, error.message, true);
    } finally {
      orderBusy = false;
      syncTicket();
    }
  }

  async function submitOrder(body) {
    if (!body || orderBusy || !api.token()) return;
    orderBusy = true;
    draft = null;
    try {
      rememberOrder(body);
      syncTicket();
      message(orderStatus, '正在提交给模拟后端……');
      const order = await request('/orders', { method: 'POST', body });
      if (order.id !== body.id) throw new Error('后端响应缺少对应的委托号。');
      rememberOrder(null);
      message(orderStatus, `${orderStatusLabel(order)} · ${order.id}`);
      await refreshAccount({ orders: true });
    } catch (error) {
      const definitive = error.status >= 400 && error.status < 500 && error.status !== 401;
      if (definitive) rememberOrder(null);
      message(orderStatus, definitive ? error.message : `${error.message} 委托结果未确认，可用原 UUID 重试。`, true);
    } finally {
      orderBusy = false;
      syncTicket();
    }
  }

  async function cancelOrder(id, button) {
    button.disabled = true;
    try {
      const order = await request(`/orders/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
      message(get('history-status'), `${orderStatusLabel(order)} · ${order.id}`);
      if (detailId === id) await showDetail(id);
      await refreshAccount({ orders: true });
    } catch (error) {
      message(get('history-status'), error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function initialize() {
    if (!api) { window.location.replace('./demo.html'); return; }
    try {
      profile = await api.enter('/client/');
      if (!profile) return;
      logout.hidden = false;
      get('profile').textContent = `${profile.login} · 本地测试账户`;
      get('workspace').hidden = false;
      pending = JSON.parse(sessionStorage.getItem(`trading.pilot.pending.${profile.id}`));
      if (pending) message(orderStatus, '有一笔结果未确认的委托，可用原 UUID 重试。', true);
      syncTicket();
      await Promise.all([loadMarkets(), refreshAccount({ orders: true })]);
    } catch (error) {
      login.hidden = false;
      message(get('status'), error.message, true);
    }
  }

  for (const button of document.querySelectorAll('[data-view]')) {
    button.addEventListener('click', () => {
      for (const tab of document.querySelectorAll('[data-view]')) {
        const active = tab === button;
        tab.setAttribute('aria-pressed', String(active));
        get(tab.dataset.view).hidden = !active;
      }
    });
  }
  market.addEventListener('change', () => { discardDraft(); selectSymbols(''); syncTicket(); loadChart(); });
  symbol.addEventListener('change', showSymbol);
  interval.addEventListener('change', loadChart);
  get('reference').addEventListener('toggle', event => {
    if (event.currentTarget.open) window.mountTradingViewReference(get('reference-chart'));
  });
  kind.addEventListener('change', syncTicket);
  get('market-refresh').addEventListener('click', () => { discardDraft(); loadMarkets(); });
  get('ticket').addEventListener('submit', previewOrder);
  get('discard').addEventListener('click', discardDraft);
  get('confirm').addEventListener('click', () => submitOrder(draft));
  retry.addEventListener('click', () => submitOrder(pending));
  get('orders-refresh').addEventListener('click', () => { message(get('history-status')); loadOrders(); });
  get('orders-prev').addEventListener('click', () => loadOrders(Math.max(0, historyOffset - 10)));
  get('orders-next').addEventListener('click', () => loadOrders(historyOffset + 10));
  get('account-refresh').addEventListener('click', () => refreshAccount());
  get('funding-more').addEventListener('click', async () => {
    try { await loadFunding(fundingCursor); }
    catch (error) { message(get('account-status'), error.message, true); }
  });
  logout.addEventListener('click', async () => {
    logout.disabled = true;
    try {
      await request('/logout', { method: 'POST' });
      message(get('status'), '已退出本地模拟账户。');
    } catch (error) {
      message(get('status'), `后端退出未确认：${error.message}`, true);
    } finally {
      api.setToken(null);
      get('workspace').hidden = true;
      get('profile').textContent = '本地 API 联调';
      logout.hidden = true;
      login.hidden = false;
    }
  });

  initialize();
})();
