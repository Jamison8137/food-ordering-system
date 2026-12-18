import { API_BASE } from './config.js';

export class ApiError extends Error {
  constructor(message, status, data) { super(message); this.status = status; this.data = data || {}; }
}

let token = localStorage.getItem('fo_token');
let onUnauthorized = null;
export const setToken = (t) => { token = t; t ? localStorage.setItem('fo_token', t) : localStorage.removeItem('fo_token'); };
export const hasToken = () => !!token;
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

async function send(method, path, body, isForm = false) {
  const headers = {};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (body && !isForm) headers['Content-Type'] = 'application/json';
  try {
    return await fetch(API_BASE + '/api' + path, {
      method, headers, body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
    });
  } catch (e) {
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0);
  }
}

async function request(method, path, body, isForm) {
  const res = await send(method, path, body, isForm);
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && token && onUnauthorized) onUnauthorized();
    throw new ApiError((data && data.error) || 'Something went wrong. Please try again.', res.status, data);
  }
  return data;
}

export const get = (p) => request('GET', p);
export const post = (p, b = {}) => request('POST', p, b);
export const put = (p, b = {}) => request('PUT', p, b);
export const patch = (p, b = {}) => request('PATCH', p, b);
export const del = (p, b) => request('DELETE', p, b);
export const upload = (p, formData) => request('POST', p, formData, true);

export async function download(path, filename) {
  const res = await send('GET', path);
  if (!res.ok) {
    let msg = 'Download failed.';
    try { msg = (await res.json()).error || msg; } catch (e) { /* ignore */ }
    throw new ApiError(msg, res.status);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
