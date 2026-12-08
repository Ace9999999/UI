(() => {
  'use strict';

  const SESSION_KEY = 'trading.auth.session.v1';
  const params = new URLSearchParams(location.search);
  const detectedApiBase = location.hostname.endsWith('.manus.computer')
    ? `${location.protocol}//${location.hostname.replace(/^\d+-/, '8080-')}/api/v1`
    : 'http://127.0.0.1:8080/api/v1';
  const API_BASE = (params.get('apiBase') || window.UI_API_BASE || detectedApiBase).replace(/\/+$/, '');
  document.querySelectorAll('a[href="../login/index.html"]').forEach(link => {
    link.href = `../login/index.html?apiBase=${encodeURIComponent(API_BASE)}`;
  });
  const labels = {
    WAITING_PAYMENT: '待线下付款', PAYMENT_RECEIVED: '已收款', PENDING_REVIEW: '待人工审核',
    APPROVED: '已批准', PROCESSING: '处理中', COMPLETED: '已完成', REJECTED: '已拒绝',
    CANCELLED: '已取消', FAILED: '失败'
  };
  const $ = selector => document.querySelector(selector);
  const list = value => Array.isArray(value) ? value
    : Array.isArray(value?.items) ? value.items
      : Array.isArray(value?.content) ? value.content : [];
  const escapeHtml = value => String(value ?? '—').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
  const money = value => value == null ? '—' : escapeHtml(value);
  const statusTag = value => `<span class="tag">${escapeHtml(labels[value] || value || '未知')}</span>`;
  const notice = (text, type = '') => {
    const node = $('#notice');
    node.textContent = text;
    node.className = `notice ${type}`;
  };

  let session;
  try { session = JSON.parse(sessionStorage.getItem(SESSION_KEY) || 'null'); }
  catch (_) { session = null; }
  let accounts = [];
  let destinations = [];
  let permissions = [];
  let withdrawalEnabled = false;
  let withdrawalStatusKnown = false;

  if (!session?.accessToken) {
    notice('未检测到当前标签页的登录 Token，请先登录后再访问资金中心。', 'error');
    const loginUrl = `../login/index.html?apiBase=${encodeURIComponent(API_BASE)}`;
    setTimeout(() => location.replace(loginUrl), 1400);
    return;
  }

  async function api(path, { method = 'GET', body } = {}) {
    const headers = { Accept: 'application/json', Authorization: `Bearer ${session.accessToken}` };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(`${API_BASE}${path}`, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        mode: 'cors', credentials: 'omit'
      });
    } catch (error) {
      throw new Error(`网络或跨域请求失败：${error.message}`);
    }
    let envelope;
    try { envelope = await response.json(); }
    catch (_) { throw new Error(`服务返回非 JSON 响应（HTTP ${response.status}）`); }
    if (!response.ok || envelope?.code !== 0) {
      throw new Error(envelope?.message || `请求失败（HTTP ${response.status}）`);
    }
    return envelope.data;
  }

  function renderAccounts() {
    const root = $('#accounts');
    if (!accounts.length) {
      root.innerHTML = '<div class="empty">暂无可展示账户数据。</div>';
      return;
    }
    root.innerHTML = accounts.map(account => {
      const id = account.accountId || account.id;
      const available = account.availableBalance ?? account.available ?? account.balance;
      const frozen = account.frozenBalance ?? account.frozen;
      const name = account.name || account.accountName || account.currency || '账户';
      const kind = String(account.accountKind || 'MAIN').toUpperCase();
      const kindLabel = ({ MAIN: '主账户', TRADING: '交易账户' })[kind] || kind;
      return `<article class="account"><strong>${escapeHtml(name)} · ${escapeHtml(kindLabel)}</strong>`
        + `<div class="id">账户 ID：${escapeHtml(id)}</div>`
        + `<div class="bal">${escapeHtml(account.currency || '')} 可用：${money(available)}</div>`
        + `${frozen != null ? `<div class="muted">冻结：${money(frozen)}</div>` : ''}</article>`;
    }).join('');

    const fundingAccounts = accounts.filter(account => String(account.accountKind || 'MAIN').toUpperCase() !== 'TRADING');
    document.querySelectorAll('select[name="accountId"]').forEach(select => {
      const previous = select.value;
      select.innerHTML = '<option value="">请选择账户</option>' + fundingAccounts.map(account => {
        const id = account.accountId || account.id;
        return `<option value="${escapeHtml(id)}">${escapeHtml(account.name || account.accountName || account.currency || '账户')}`
          + ` · ${escapeHtml(account.accountKind || 'MAIN')}</option>`;
      }).join('');
      if (fundingAccounts.some(account => (account.accountId || account.id) === previous)) select.value = previous;
    });
  }

  function renderRecords(selector, items, type) {
    const root = $(selector);
    if (!items.length) {
      root.innerHTML = '<div class="empty">暂无记录。</div>';
      return;
    }
    root.innerHTML = items.map(item => {
      const id = item.id || item.depositId || item.withdrawalId;
      const amount = item.amount ?? item.requestedAmount;
      return `<article class="record"><div class="record-top"><b>${escapeHtml(type === 'deposit' ? '充值' : '提现')}`
        + ` · ${money(amount)} ${escapeHtml(item.currency || '')}</b>${statusTag(item.status || item.state)}</div>`
        + `<dl><dt>申请编号</dt><dd>${escapeHtml(id)}</dd><dt>账户</dt><dd>${escapeHtml(item.accountId)}</dd>`
        + `${type === 'withdrawal' && item.fee != null ? `<dt>手续费</dt><dd>${money(item.fee)} ${escapeHtml(item.currency || '')}</dd>` : ''}`
        + `${type === 'withdrawal' && item.frozenAmount != null ? `<dt>冻结金额</dt><dd>${money(item.frozenAmount)} ${escapeHtml(item.currency || '')}</dd>` : ''}`
        + `${item.createdAt ? `<dt>申请时间</dt><dd>${escapeHtml(item.createdAt)}</dd>` : ''}`
        + `${item.manualReference ? `<dt>人工参考号</dt><dd>${escapeHtml(item.manualReference)}</dd>` : ''}</dl>`
        + `${type === 'withdrawal' && item.status === 'PENDING_REVIEW' ? `<button class="btn secondary cancel" data-id="${escapeHtml(id)}">取消申请</button>` : ''}</article>`;
    }).join('');
    root.querySelectorAll('.cancel').forEach(button => {
      button.onclick = async () => {
        if (!confirm('确定提交取消申请？')) return;
        button.disabled = true;
        try {
          await api(`/withdrawals/${encodeURIComponent(button.dataset.id)}/cancel`, { method: 'POST', body: {} });
          notice('取消请求已提交；列表正在从服务端刷新。', 'ok');
          await loadData();
        } catch (error) {
          notice(error.message, 'error');
          button.disabled = false;
        }
      };
    });
  }

  function renderDestinations(destinationRequestSucceeded) {
    const select = $('#withdrawForm select[name="destinationId"]');
    const hint = $('#destinationHint');
    const submit = $('#withdrawForm button[type="submit"]');
    if (!withdrawalStatusKnown) {
      select.innerHTML = '<option value="">提现状态暂不可用</option>';
      select.disabled = true;
      submit.disabled = true;
      hint.textContent = '无法读取服务端提现开关状态，请刷新后重试。';
      return;
    }
    if (!withdrawalEnabled) {
      select.innerHTML = '<option value="">提现功能未开启</option>';
      select.disabled = true;
      submit.disabled = true;
      hint.textContent = '提现功能当前未开启，暂不能申请；即使存在已验证目的地也不会受理。';
      return;
    }
    if (!destinationRequestSucceeded) {
      select.innerHTML = '<option value="">提现目的地暂不可用</option>';
      select.disabled = true;
      submit.disabled = true;
      hint.textContent = '读取已验证提现目的地失败，请刷新后重试。';
      return;
    }
    if (!destinations.length) {
      select.innerHTML = '<option value="">暂无已验证目的地</option>';
      select.disabled = true;
      submit.disabled = true;
      hint.textContent = '尚无已验证提现目的地，暂不能申请。';
      return;
    }
    select.disabled = false;
    submit.disabled = false;
    hint.textContent = '管理员在线下核实并处理出款；平台不会自动向银行或钱包付款。';
    select.innerHTML = '<option value="">请选择提现目的地</option>' + destinations.map(destination =>
      `<option value="${escapeHtml(destination.id || destination.destinationId)}">`
      + `${escapeHtml(destination.label || destination.type || '提现目的地')} · ${escapeHtml(destination.currency || '')}</option>`
    ).join('');
  }

  function validateAmount(amount) {
    const value = Number(amount);
    if (!Number.isFinite(value) || value <= 0) return '请输入大于 0 的有效金额。';
    if (!/^\d+(\.\d{1,8})?$/.test(String(amount))) return '金额最多支持 8 位小数。';
    return '';
  }

  function bindForm(formSelector, endpoint, isWithdrawal) {
    const form = $(formSelector);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const button = form.querySelector('button[type="submit"]');
      const message = form.querySelector('.form-msg');
      const data = new FormData(form);
      const amount = String(data.get('amount') || '').trim();
      const validationError = validateAmount(amount);
      if (validationError) {
        message.textContent = validationError;
        message.className = 'form-msg error';
        return;
      }
      if (!data.get('accountId')) {
        message.textContent = '请选择账户。';
        message.className = 'form-msg error';
        return;
      }
      if (isWithdrawal && (!withdrawalStatusKnown || !withdrawalEnabled)) {
        message.textContent = withdrawalStatusKnown ? '提现功能当前未开启。' : '暂时无法确认提现功能状态，请刷新后重试。';
        message.className = 'form-msg error';
        return;
      }
      if (isWithdrawal && !data.get('destinationId')) {
        message.textContent = '尚无可用的已验证提现目的地，暂不能申请。';
        message.className = 'form-msg error';
        return;
      }
      button.disabled = true;
      message.textContent = '正在提交…';
      message.className = 'form-msg';
      const body = {
        accountId: data.get('accountId'), amount,
        idempotencyKey: crypto.randomUUID(),
        ...(isWithdrawal ? { destinationId: data.get('destinationId') } : {})
      };
      try {
        await api(endpoint, { method: 'POST', body });
        message.textContent = '申请已提交。处理状态以服务端记录为准。';
        message.className = 'form-msg ok';
        form.elements.amount.value = '';
        await loadData();
      } catch (error) {
        message.textContent = error.message;
        message.className = 'form-msg error';
      } finally {
        button.disabled = isWithdrawal && (!withdrawalStatusKnown || !withdrawalEnabled || !destinations.length);
      }
    });
  }

  function renderAdminList(selector, result, kind) {
    const root = $(selector);
    if (result.status === 'rejected') {
      root.innerHTML = `<div class="empty">队列读取失败：${escapeHtml(result.reason.message)}</div>`;
      return;
    }
    const items = list(result.value);
    if (!items.length) {
      root.innerHTML = '<div class="empty">暂无待处理记录。</div>';
      return;
    }
    root.innerHTML = items.map(item => {
      const id = item.id || item.depositId || item.withdrawalId;
      const state = item.status || item.state;
      const actions = [];
      if (kind === 'deposit') {
        if (state === 'WAITING_PAYMENT' && permissions.includes('FUNDING_REVIEW')) actions.push(['receive', '确认线下收款'], ['reject', '拒绝申请']);
        if (state === 'PENDING_REVIEW') {
          if (permissions.includes('FUNDING_SETTLE')) actions.push(['approve', '批准']);
          if (permissions.includes('FUNDING_REVIEW')) actions.push(['reject', '拒绝']);
        }
      } else {
        if (state === 'PENDING_REVIEW') {
          if (permissions.includes('FUNDING_SETTLE')) actions.push(['approve', '批准']);
          if (permissions.includes('FUNDING_REVIEW')) actions.push(['reject', '拒绝']);
        }
        if (state === 'APPROVED' && permissions.includes('FUNDING_SETTLE')) actions.push(['process', '开始处理']);
        if (state === 'PROCESSING' && permissions.includes('FUNDING_SETTLE')) actions.push(['complete', '记录出款完成'], ['fail', '记录出款失败']);
      }
      return `<article class="record"><div class="record-top"><b>${escapeHtml(id)} · ${money(item.amount)} ${escapeHtml(item.currency || '')}</b>${statusTag(state)}</div>`
        + `<div class="row-actions">${actions.map(([action, label]) => `<button class="btn secondary review" data-id="${escapeHtml(id)}" data-state="${escapeHtml(state)}" data-act="${action}">${label}</button>`).join('') || '<span class="muted">当前状态无可用操作</span>'}</div>`
        + '<div class="review-msg form-msg"></div></article>';
    }).join('');
    root.querySelectorAll('.review').forEach(button => button.onclick = () => review(button, kind));
  }

  async function review(button, kind) {
    const card = button.closest('.record');
    const id = button.dataset.id;
    const action = button.dataset.act;
    const reason = prompt('请填写本次人工操作原因（必填）：');
    if (reason === null) return;
    if (!reason.trim()) {
      card.querySelector('.review-msg').textContent = '原因必填，未提交。';
      card.querySelector('.review-msg').className = 'review-msg form-msg error';
      return;
    }
    let reference = '';
    const state = button.dataset.state;
    const needsReference = (kind === 'deposit' && ['receive', 'approve'].includes(action))
      || (kind === 'deposit' && action === 'reject' && state === 'PENDING_REVIEW')
      || (kind === 'withdrawal' && ['complete', 'fail'].includes(action));
    if (needsReference) {
      reference = prompt('请填写真实的线下核验/结算参考号（必填）：');
      if (reference === null) return;
      if (!reference.trim()) {
        card.querySelector('.review-msg').textContent = '人工参考号必填，未提交。';
        card.querySelector('.review-msg').className = 'review-msg form-msg error';
        return;
      }
    }
    button.disabled = true;
    try {
      const base = kind === 'deposit' ? `/admin/funding/deposits/${encodeURIComponent(id)}`
        : `/admin/funding/withdrawals/${encodeURIComponent(id)}`;
      const body = { reason: reason.trim(), ...(needsReference ? { manualReference: reference.trim() } : {}) };
      await api(`${base}/${action}`, { method: 'POST', body });
      notice('人工操作已由服务端处理，正在重新读取审核队列。', 'ok');
      await loadAdmin();
    } catch (error) {
      card.querySelector('.review-msg').textContent = error.message;
      card.querySelector('.review-msg').className = 'review-msg form-msg error';
      button.disabled = false;
    }
  }

  async function loadAdmin() {
    const [deposits, withdrawals] = await Promise.allSettled([
      api('/admin/funding/deposits'), api('/admin/funding/withdrawals')
    ]);
    renderAdminList('#adminDeposits', deposits, 'deposit');
    renderAdminList('#adminWithdrawals', withdrawals, 'withdrawal');
  }

  async function loadData() {
    notice('正在刷新账户与资金记录…');
    const results = await Promise.allSettled([
      api('/accounts/me'), api('/payments/deposits'), api('/funding/payout-destinations'),
      api('/withdrawals'), api('/funding/withdrawal-status')
    ]);
    const failure = results.find(result => result.status === 'rejected');
    if (results[0].status === 'fulfilled') {
      accounts = list(results[0].value);
      renderAccounts();
    } else {
      $('#accounts').innerHTML = `<div class="empty">账户读取失败：${escapeHtml(results[0].reason.message)}</div>`;
    }
    if (results[1].status === 'fulfilled') renderRecords('#deposits', list(results[1].value), 'deposit');
    else $('#deposits').innerHTML = `<div class="empty">充值历史读取失败：${escapeHtml(results[1].reason.message)}</div>`;
    destinations = results[2].status === 'fulfilled' ? list(results[2].value) : [];
    if (results[3].status === 'fulfilled') renderRecords('#withdrawals', list(results[3].value), 'withdrawal');
    else $('#withdrawals').innerHTML = `<div class="empty">提现历史读取失败：${escapeHtml(results[3].reason.message)}</div>`;
    withdrawalStatusKnown = results[4].status === 'fulfilled';
    withdrawalEnabled = withdrawalStatusKnown && results[4].value?.enabled === true;
    renderDestinations(results[2].status === 'fulfilled');
    notice(failure ? `部分数据未能加载：${failure.reason.message}` : '账户与资金记录已完成服务端同步。', failure ? 'error' : 'ok');
    if (!$('#admin').hidden) await loadAdmin();
  }

  async function init() {
    bindForm('#depositForm', '/payments/deposits', false);
    bindForm('#withdrawForm', '/withdrawals', true);
    $('#reload').onclick = loadData;
    try {
      const permissionData = await api('/users/me/permissions');
      permissions = list(permissionData).map(item => typeof item === 'string' ? item : (item.code || item.permissionCode));
      if (permissions.some(code => ['FUNDING_REVIEW', 'FUNDING_SETTLE'].includes(code))) {
        $('#admin').hidden = false;
        await loadAdmin();
      }
    } catch (error) {
      notice(`权限读取失败，审核区未显示：${error.message}`, 'error');
    }
    await loadData();
  }

  init();
})();
