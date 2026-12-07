(() => {
  'use strict';

  if (location.protocol !== 'http:' || location.port !== '8081' ||
      !['127.0.0.1', 'localhost'].includes(location.hostname)) return;

  const base = 'http://127.0.0.1:47327/api/pilot';
  const key = 'trading.pilot.session.v1';

  function detailMessage(detail) {
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return detail.map(item => {
      const field = item.loc?.slice(1).join('.');
      return [field, item.msg].filter(Boolean).join('：');
    }).filter(Boolean).join('；');
    return detail ? JSON.stringify(detail) : '';
  }

  async function request(path, { method = 'GET', body, auth = true } = {}) {
    const headers = { Accept: 'application/json' };
    const token = auth && sessionStorage.getItem(key);
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(`${base}${path}`, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(8000),
      });
    } catch (error) {
      throw new Error('本地模拟 API 无法连接或响应超时。', { cause: error });
    }
    const data = await response.json().catch(() => null);
    if (!response.ok || data === null) {
      const error = new Error(detailMessage(data?.detail) || `本地 API 请求失败（HTTP ${response.status}）`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  window.PilotPreview = Object.freeze({
    base,
    enabled: new URLSearchParams(location.search).get('mode') === 'pilot',
    token: () => sessionStorage.getItem(key),
    setToken(token) {
      if (token) sessionStorage.setItem(key, token);
      else sessionStorage.removeItem(key);
    },
    request,
  });
  for (const link of document.querySelectorAll('[data-pilot-entry]')) link.hidden = false;
})();
