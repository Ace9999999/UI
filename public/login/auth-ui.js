(() => {
  'use strict';

  const params = new URLSearchParams(window.location.search);
  const isLocal = location.protocol === 'http:' && location.port === '8081' &&
    ['127.0.0.1', 'localhost'].includes(location.hostname);
  const legacy = isLocal && params.get('mode') === 'legacy';
  const pilot = isLocal && !legacy ? window.PilotPreview : null;
  const API_BASE = pilot?.base || (legacy ? 'http://127.0.0.1:8080/api/v1' : '');
  const authUnavailable = '正式认证后端尚未接入，请勿输入真实账号或密码。';
  const expired = '登录已失效，请重新登录。';
  const STORAGE_KEY = 'trading.auth.session.v1';
  const panel = document.querySelector('.panel');
  if (!panel) return;

  let session = API_BASE ? readSession() : null;
  let pilotProfile = null;
  let mode = 'login';
  let refreshTimer = null;
  let refreshInFlight = null;

  const heading = panel.querySelector('h2');
  const fields = Array.from(panel.querySelectorAll('.field')).slice(0, 2);
  const loginField = fields[0];
  const passwordField = fields[1];
  const loginInput = loginField?.querySelector('input');
  const passwordInput = passwordField?.querySelector('input');
  const submitSource = panel.querySelector('.btn');
  const modeToggle = panel.querySelector('.invite');
  const note = panel.querySelector('.note');
  if (!heading || !loginField || !passwordField || !loginInput || !passwordInput || !submitSource || !modeToggle) return;

  const form = document.createElement('form');
  form.id = 'auth-form';
  form.noValidate = true;
  form.setAttribute('aria-label', '账户认证');
  panel.insertBefore(form, loginField);
  form.append(loginField, passwordField);
  const submit = document.createElement('button');
  submit.type = 'submit';
  submit.disabled = !API_BASE;
  submit.className = 'btn';
  submit.id = 'auth-submit';
  submitSource.replaceWith(submit);
  form.append(submit);

  loginInput.id = 'auth-login-id';
  loginInput.type = 'text';
  loginInput.disabled = !API_BASE;
  loginInput.value = '';
  loginInput.placeholder = '邮箱或登录 ID';
  loginInput.autocomplete = 'username';
  loginInput.required = true;
  loginInput.maxLength = 254;
  loginField.querySelector('label').htmlFor = loginInput.id;
  loginField.querySelector('label').textContent = '邮箱或登录 ID';

  passwordInput.id = 'auth-password';
  passwordInput.disabled = !API_BASE;
  passwordInput.value = '';
  passwordInput.placeholder = '至少 12 个字符';
  passwordInput.autocomplete = 'current-password';
  passwordInput.required = true;
  passwordInput.minLength = 12;
  passwordInput.maxLength = 128;
  passwordField.querySelector('label').htmlFor = passwordInput.id;
  passwordField.querySelector('label').textContent = '密码';

  const confirmField = document.createElement('div');
  confirmField.className = 'field';
  confirmField.hidden = true;
  confirmField.innerHTML = '<label for="auth-password-confirm">确认密码</label><div class="inp"><input id="auth-password-confirm" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="再次输入密码"></div>';
  form.insertBefore(confirmField, submit);
  const confirmInput = confirmField.querySelector('input');
  passwordInput.autocomplete = 'current-password';
  const inviteField = document.createElement('div');
  inviteField.className = 'field';
  inviteField.hidden = true;
  inviteField.innerHTML = '<label for="pilot-invite">邀请码</label><div class="inp"><input id="pilot-invite" type="text" autocomplete="off" maxlength="256"></div>';
  const inviteInput = inviteField.querySelector('input');
  if (pilot) form.insertBefore(inviteField, submit);

  const feedback = document.createElement('p');
  feedback.id = 'auth-feedback';
  feedback.className = 'auth-feedback';
  feedback.setAttribute('role', 'status');
  feedback.setAttribute('aria-live', 'polite');
  feedback.style.cssText = 'min-height:24px;margin:14px 0 0;color:#d8c28c;font-size:14px;line-height:1.5;overflow-wrap:anywhere';
  form.append(feedback);

  const sessionPanel = document.createElement('section');
  sessionPanel.id = 'auth-session';
  sessionPanel.hidden = true;
  sessionPanel.setAttribute('aria-live', 'polite');
  sessionPanel.style.cssText = 'margin-top:22px;padding:18px;border:1px solid rgba(231,196,119,.25);border-radius:14px;background:rgba(255,255,255,.025);color:#ddd;font-size:14px;line-height:1.7';
  sessionPanel.innerHTML = '<h3 style="margin:0 0 10px;color:#e7c477;font-size:18px">已登录</h3><p data-profile style="margin:0 0 12px;overflow-wrap:anywhere"></p><p data-expiry style="margin:0 0 14px;color:#999"></p><div style="display:flex;flex-wrap:wrap;gap:8px"><button type="button" data-refresh class="auth-action">立即刷新 Token</button><button type="button" data-client class="auth-action">打开前台</button><button type="button" data-logout class="auth-action">退出登录</button></div>';
  if (pilot) sessionPanel.querySelector('[data-refresh]').hidden = true;
  panel.insertBefore(sessionPanel, note || null);
  const localStyle = document.createElement('style');
  localStyle.textContent = '.auth-action{border:1px solid rgba(231,196,119,.35);border-radius:9px;background:#171719;color:#e7c477;padding:9px 12px;cursor:pointer;font:inherit}.auth-action:hover{background:#222}#auth-submit{width:100%;border:0;cursor:pointer;font-family:inherit}#auth-submit:disabled,.auth-action:disabled{opacity:.6;cursor:wait}#auth-form .field[hidden],#auth-session[hidden]{display:none!important}';
  document.head.append(localStyle);

  if (note) {
    Array.from(note.childNodes).forEach(node => {
      if (node.nodeType === Node.TEXT_NODE) node.remove();
    });
    note.append(document.createTextNode(pilot ? '本地模拟 API · 仅使用测试账户。' :
      API_BASE ? 'Token 仅临时保存在当前标签页会话中。' : authUnavailable));
    if (API_BASE) note.title = `API: ${API_BASE}`;
  }
  modeToggle.setAttribute('role', 'button');
  modeToggle.tabIndex = 0;
  modeToggle.setAttribute('aria-controls', 'auth-form');
  modeToggle.style.cursor = 'pointer';
  modeToggle.innerHTML = '';
  const toggleLabel = document.createElement('span');
  modeToggle.append(toggleLabel);
  const arrow = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  arrow.setAttribute('width', '14'); arrow.setAttribute('height', '14'); arrow.setAttribute('viewBox', '0 0 24 24'); arrow.setAttribute('fill', 'none'); arrow.setAttribute('stroke', '#e7c477'); arrow.setAttribute('stroke-width', '2'); arrow.setAttribute('stroke-linecap', 'round'); arrow.setAttribute('stroke-linejoin', 'round');
  arrow.innerHTML = '<path d="M5 12h13M13 6l6 6-6 6"/>';
  modeToggle.append(arrow);

  function readSession() {
    if (pilot) return pilot.token() ? { accessToken: pilot.token(), role: pilot.role() } : null;
    try {
      const value = sessionStorage.getItem(STORAGE_KEY);
      return value ? JSON.parse(value) : null;
    } catch (_) { return null; }
  }

  function saveSession(value) {
    session = value;
    if (pilot) {
      pilotProfile = null;
      pilot.setToken(value?.accessToken, value?.role);
    } else if (value) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(value));
    else sessionStorage.removeItem(STORAGE_KEY);
    scheduleRefresh();
    renderSession();
  }

  function setMessage(message, isError = false) {
    feedback.textContent = message || '';
    feedback.style.color = isError ? '#ff9999' : '#d8c28c';
    feedback.setAttribute('role', isError ? 'alert' : 'status');
  }

  async function decodeResponse(response) {
    let envelope;
    try { envelope = await response.json(); }
    catch (_) { throw new Error(`服务返回非 JSON 响应（HTTP ${response.status}）`); }
    if (!response.ok || envelope?.code !== 0) {
      const requestId = envelope?.requestId ? `（请求编号 ${envelope.requestId}）` : '';
      throw new Error(`${envelope?.message || `请求失败（HTTP ${response.status}）`}${requestId}`);
    }
    return envelope.data;
  }

  async function send(path, { method = 'GET', body, auth = true, retry = true } = {}) {
    if (pilot) return pilot.request(path, { method, body, auth });
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth && session?.accessToken) headers.Authorization = `Bearer ${session.accessToken}`;
    const response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      mode: 'cors',
      credentials: 'omit',
      redirect: 'error'
    });
    if (response.status === 401 && auth && retry && session?.refreshToken) {
      await refreshTokens();
      return send(path, { method, body, auth, retry: false });
    }
    return decodeResponse(response);
  }

  async function refreshTokens() {
    if (refreshInFlight) return refreshInFlight;
    if (!session?.refreshToken) throw new Error('没有可用的刷新 Token，请重新登录');
    refreshInFlight = (async () => {
      const next = await send('/auth/token/refresh', { method: 'POST', body: { refreshToken: session.refreshToken }, auth: false });
      saveSession(next);
      return next;
    })();
    try { return await refreshInFlight; }
    finally { refreshInFlight = null; }
  }

  async function loadProfile() {
    try {
      const profile = pilot ? await pilot.verifySession() : await send('/users/me');
      if (pilot) pilotProfile = profile;
      renderSession(profile);
      return profile;
    } catch (error) {
      if (pilot && error.status === 401) {
        saveSession(null);
        throw new Error(`${expired} ${error.message}`, { cause: error });
      }
      throw error;
    }
  }

  function scheduleRefresh() {
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = null;
    if (!session?.refreshToken) return;
    const lifetime = Math.max(30, Number(session.expiresInSeconds) || 900);
    refreshTimer = setTimeout(async () => {
      try {
        await refreshTokens();
        await loadProfile();
        setMessage('登录状态已自动续期。');
      } catch (error) {
        setMessage(`自动刷新失败：${error.message}。请检查网络或手动重新登录。`, true);
      }
    }, Math.max(1000, lifetime * 800));
  }

  function renderSession(profile) {
    const loggedIn = Boolean(session?.accessToken && (pilot ? pilotProfile : session?.refreshToken));
    form.hidden = loggedIn;
    modeToggle.hidden = loggedIn;
    sessionPanel.hidden = !loggedIn;
    if (!loggedIn) return;
    const data = profile || pilotProfile || session.user || {};
    const profileNode = sessionPanel.querySelector('[data-profile]');
    const name = data.loginId || data.login;
    profileNode.textContent = name ? `${name} · ${data.status || '已认证'}` :
      ({ admin: '总账户', operator: '运营账号', sub_account: '子账户' })[data.role] || `用户 ${data.id || '(资料加载中)'}`;
    const expiryNode = sessionPanel.querySelector('[data-expiry]');
    expiryNode.textContent = pilot ? '当前标签页已连接本地模拟账户。' :
      `Access Token 有效期：${session.expiresInSeconds || '未知'} 秒；刷新 Token 不会在页面显示。`;
  }

  function setMode(next) {
    mode = next;
    panel.dataset.authMode = next;
    const registering = mode === 'register';
    heading.textContent = registering ? '创建账户' : '登录';
    submit.textContent = registering ? '创建账户' : '登录';
    toggleLabel.textContent = registering ? '已有账户？返回登录' : '没有账户？立即注册';
    confirmField.hidden = !registering;
    confirmInput.required = registering;
    inviteField.hidden = !registering;
    inviteInput.required = Boolean(pilot && registering);
    passwordInput.autocomplete = registering ? 'new-password' : 'current-password';
    setMessage(registering ? (pilot ? '请输入本地模拟环境的邀请码。' : '新账户默认为只读/待审核状态，不会自动获得交易权限。') : '请输入已有账户凭据。');
  }

  modeToggle.addEventListener('click', () => setMode(mode === 'login' ? 'register' : 'login'));
  modeToggle.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setMode(mode === 'login' ? 'register' : 'login'); }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!API_BASE || submit.disabled) return;
    const registering = mode === 'register';
    const loginId = loginInput.value.trim();
    const password = passwordInput.value;
    if (!loginId || !password) return setMessage('请填写登录 ID 和密码。', true);
    if ((!pilot || registering) && (password.length < 12 || password.length > 128)) return setMessage('密码长度必须为 12–128 个字符。', true);
    if ((!pilot || registering) && new TextEncoder().encode(password).length > 72) return setMessage('密码的 UTF-8 编码不能超过 72 字节。', true);
    if (registering && password !== confirmInput.value) return setMessage('两次输入的密码不一致。', true);
    const invite = inviteInput.value.trim();
    if (pilot && registering && !invite) return setMessage('请填写邀请码。', true);
    submit.disabled = true;
    setMessage(registering ? '正在创建账户……' : '正在登录……');
    modeToggle.hidden = true;
    try {
      const action = registering ? '/register' : '/login';
      const body = pilot ? { login: loginId, password, ...(registering ? { invite } : {}) } : { loginId, password };
      const result = pilot && !registering ? await pilot.signIn(body) :
        await send(pilot ? action : `/auth${action}`, { method: 'POST', auth: false, body });
      if (pilot && (typeof result.token !== 'string' || !result.token)) throw new Error('本地 API 未返回登录 Token。');
      if (pilot && !pilot.destination(result.role)) throw new Error('后端返回了未配置的账户角色。');
      saveSession(pilot ? { accessToken: result.token, role: result.role } : result);
      passwordInput.value = '';
      confirmInput.value = '';
      inviteInput.value = '';
      setMessage('正在核对会话……');
      try {
        const profile = await loadProfile();
        if (pilot && !registering) window.location.assign(pilot.destination(profile.role));
        else setMessage(pilot ? '认证成功，已连接本地模拟 API。' : '认证成功，已连接真实后端。');
      } catch (error) { setMessage(`会话未确认：${error.message}`, true); }
    } catch (error) {
      setMessage(error.message, true);
    } finally { submit.disabled = false; renderSession(); }
  });

  sessionPanel.querySelector('[data-refresh]').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    try { await refreshTokens(); await loadProfile(); setMessage('Token 已刷新并轮换，当前登录状态有效。'); }
    catch (error) { setMessage(`刷新失败：${error.message}`, true); }
    finally { button.disabled = false; }
  });
  sessionPanel.querySelector('[data-client]').addEventListener('click', () => {
    window.location.href = pilot ? pilot.destination(pilotProfile.role) : '/client/demo.html';
  });
  sessionPanel.querySelector('[data-logout]').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    let failure;
    try {
      if (pilot && session?.accessToken) {
        await pilot.request('/logout', { method: 'POST', operations: pilot.role() !== 'tester' });
      } else if (session?.accessToken) await send('/auth/logout', { method: 'POST' });
    }
    catch (error) { failure = error; }
    finally {
      saveSession(null);
      form.reset();
      setMode('login');
      setMessage(failure ? `后端退出未确认：${failure.message}` : '已清除此标签页登录状态。', Boolean(failure));
      button.disabled = false;
    }
  });

  setMode('login');
  if (API_BASE) renderSession();
  else {
    for (const control of [loginInput, passwordInput, confirmInput, submit]) control.disabled = true;
    modeToggle.hidden = true;
    setMessage('当前为页面预览，登录和注册暂不可用。');
  }
  if (pilot && params.get('reason') === 'expired') setMessage(expired, true);
  if (session?.accessToken && (pilot || session?.refreshToken)) {
    renderSession();
    setMessage('正在恢复当前标签页的登录状态……');
    if (pilot) { submit.disabled = true; modeToggle.hidden = true; }
    loadProfile().then(() => setMessage('登录状态已恢复。'))
      .catch(error => setMessage(`会话恢复失败：${error.message}`, true))
      .finally(() => { if (pilot) { submit.disabled = false; renderSession(); } });
  }
})();
