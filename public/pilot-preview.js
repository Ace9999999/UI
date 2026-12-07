(() => {
  'use strict';

  if (location.protocol !== 'http:' || location.port !== '8081' ||
      !['127.0.0.1', 'localhost'].includes(location.hostname)) return;

  const base = 'http://127.0.0.1:47327/api/pilot';
  const ops = 'http://127.0.0.1:47327/api/ops';
  const key = 'trading.pilot.session.v1';
  const roleKey = 'trading.pilot.role.v1';
  const destinations = new Map([
    ['tester', '/client/'], ['sub_account', '/sub-account/'], ['admin', '/admin/'], ['operator', '/admin/'],
  ]);
  const destination = role => destinations.get(role);
  const token = () => sessionStorage.getItem(key);
  const role = () => sessionStorage.getItem(roleKey) || 'tester';

  function setToken(value, identityRole = 'tester') {
    if (value) {
      sessionStorage.setItem(key, value);
      sessionStorage.setItem(roleKey, identityRole);
    } else {
      sessionStorage.removeItem(key);
      sessionStorage.removeItem(roleKey);
    }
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
      try {
        return await request('/login', { method: 'POST', body, auth: false, operations: true });
      } catch (opsError) {
        if (opsError.status === 404) throw error;
        throw opsError;
      }
    }
  }

  async function verifySession() {
    const expected = role();
    let profile;
    const options = { operations: true };
    if (expected === 'tester') profile = await request('/me');
    else if (expected === 'sub_account') profile = await request('/sub-account/me', options);
    else if (destination(expected) === '/admin/') {
      const midnight = new Date();
      midnight.setHours(0, 0, 0, 0);
      const dashboard = await request(`/dashboard?since=${Math.floor(midnight.getTime() / 1000)}`, options);
      return { role: expected, dashboard };
    }
    if (!profile || profile.role !== expected || !destination(profile.role)) {
      setToken(null);
      throw new Error('后端未确认此账户的工作台角色。');
    }
    return profile;
  }

  function toLogin(reason) {
    if (reason === 'expired') setToken(null);
    window.location.replace(reason ? `/login/?reason=${reason}` : '/login/');
  }

  async function enter(route) {
    if (!token()) { toLogin(); return null; }
    let profile;
    try {
      profile = await verifySession();
    } catch (error) {
      if (error.status !== 401) throw error;
      toLogin('expired');
      return null;
    }
    if (destination(profile.role) === route) return profile;
    window.location.replace(destination(profile.role));
    return null;
  }

  window.PilotPreview = Object.freeze({
    base,
    token, role, setToken, destination, request, signIn, verifySession, enter, toLogin,
  });
})();
