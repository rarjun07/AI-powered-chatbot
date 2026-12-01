const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api').replace(/\/$/, '');

async function request(path, { token, body, ...options } = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status}).`;
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return data;
}

export const api = {
  authenticate(mode, credentials) {
    return request(`/auth/${mode}`, { method: 'POST', body: credentials });
  },
  getCurrentUser(token) {
    return request('/auth/me', { token });
  },
  listConversations(token) {
    return request('/conversations', { token });
  },
  getConversation(token, id) {
    return request(`/conversations/${id}`, { token });
  },
  createConversation(token, title) {
    return request('/conversations', { token, method: 'POST', body: { title } });
  },
  sendMessage(token, id, content) {
    return request(`/conversations/${id}/messages`, {
      token,
      method: 'POST',
      body: { content },
    });
  },
};
