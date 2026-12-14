const API_ROOT = (import.meta.env.VITE_API_URL || '/api').replace(/\/+$/, '');
const LEGACY_TOKEN_KEY = 'pathway-api-token';

export function setAccessToken() {
  localStorage.removeItem(LEGACY_TOKEN_KEY);
}

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  let response;
  try {
    response = await fetch(`${API_ROOT}${path.startsWith('/') ? path : `/${path}`}`, { ...options, headers, credentials: 'include' });
  } catch {
    throw new Error('Cannot reach the Pathway API. Start the backend on port 8000.');
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail;
    if (response.status === 401 && path.endsWith('/auth/login')) {
      throw new Error("Email or password is incorrect. If you haven't registered yet, create an account first.");
    }
    if (typeof detail === 'string') throw new Error(detail);
    if (Array.isArray(detail)) {
      const messages = detail.map((issue) => {
        const field = Array.isArray(issue.loc) ? issue.loc.at(-1) : '';
        const label = field ? `${String(field).replaceAll('_', ' ')}: ` : '';
        return `${label}${issue.msg || 'Check this value'}`;
      });
      throw new Error(messages.join(' '));
    }
    throw new Error(`Request failed (${response.status})`);
  }
  return payload;
}
