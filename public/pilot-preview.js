(() => {
  'use strict';

  if (location.protocol !== 'http:' || location.port !== '8081' ||
      !['127.0.0.1', 'localhost'].includes(location.hostname)) return;

  const base = 'http://127.0.0.1:47327/api/pilot';
  const ops = 'http://127.0.0.1:47327/api/ops';
  const key = 'trading.pilot.session.v1';
  const roleKey = 'trading.pilot.role.v1';
  const loginErrorKey = 'trading.pilot.login-error.v1';
  const destinations = new Map([
    ['customer', '/client/'], ['sub_account', '/sub-account/'], ['master_account', '/admin/'],
    ['operator', '/admin/'], ['operator_admin', '/admin/'],
  ]);
  const destination = role => destinations.get(role);
  const token = () => sessionStorage.getItem(key);
  const role = () => sessionStorage.getItem(roleKey);
  const isOperations = role => role === 'operator' || role === 'operator_admin';

  function setToken(value, identityRole) {
    if (value) {
      sessionStorage.setItem(key, value);
      sessionStorage.setItem(roleKey, identityRole);
    } else {
      sessionStorage.removeItem(key);
      sessionStorage.removeItem(roleKey);
    }
  }

  function validateIdentity(profile) {
    const route = destination(profile?.account_role);
    if (!route) throw new Error('后端返回了未配置的账户角色。');
    if (profile.workspace_path !== route) throw new Error('后端返回的工作台路径与账户角色不一致。');
    return profile;
  }

  function detailMessage(detail) {
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return detail.map(item => {
      const field = item.loc?.slice(1).join('.');
      return [field, item.msg].filter(Boolean).join('：');
    }).filter(Boolean).join('；');
    return detail ? JSON.stringify(detail) : '';
  }

  async function request(path, { method = 'GET', body, auth = true, operations = false } = {}) {
    const headers = { Accept: 'application/json' };
    const accessToken = auth && token();
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(`${operations ? ops : base}${path}`, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'omit', redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(8000),
      });
    } catch (error) {
      throw new Error('本地服务未启动，或本地模拟 API 无法连接或响应超时。', { cause: error });
    }
    const data = await response.json().catch(() => null);
    if (!response.ok || data === null) {
      const error = new Error(detailMessage(data?.detail) || `本地 API 请求失败（HTTP ${response.status}）`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  async function signIn(body) {
    try {
      return await request('/login', { method: 'POST', body, auth: false });
    } catch (error) {
      if (error.status !== 401 || error.message !== 'bad_login') throw error;
      return request('/login', { method: 'POST', body, auth: false, operations: true });
    }
  }

  async function verifySession() {
    const expected = role();
    if (!destination(expected)) {
      setToken(null);
      throw new Error('当前会话的账户角色无法识别，请重新登录。');
    }
    const subAccount = expected === 'sub_account';
    const profile = await request(subAccount ? '/sub-account/me' : '/me', {
      operations: subAccount || isOperations(expected),
    });
    try {
      validateIdentity(profile);
      if (profile.account_role !== expected) throw new Error('账户角色已改变，请重新登录。');
    } catch (error) {
      setToken(null);
      throw error;
    }
    return profile;
  }

  function toLogin(reason, detail) {
    if (reason === 'expired') {
      setToken(null);
      if (detail) sessionStorage.setItem(loginErrorKey, detail);
    }
    window.location.replace(reason ? `/login/?reason=${reason}` : '/login/');
  }

  function takeLoginError() {
    const message = sessionStorage.getItem(loginErrorKey);
    sessionStorage.removeItem(loginErrorKey);
    return message;
  }

  async function enter(route) {
    if (!token()) { toLogin(); return null; }
    let profile;
    try {
      profile = await verifySession();
    } catch (error) {
      if (error.status !== 401) throw error;
      toLogin('expired', error.message);
      return null;
    }
    if (profile.workspace_path === route) return profile;
    window.location.replace(profile.workspace_path);
    return null;
  }

  window.PilotPreview = Object.freeze({
    base,
    token, role, setToken, isOperations, validateIdentity, request, signIn, verifySession, enter, toLogin, takeLoginError,
  });
})();
