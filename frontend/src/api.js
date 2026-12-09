const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api').replace(/\/$/, '');

async function request(path, { token, body, timeoutMs = 15000, ...options } = {}) {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      signal: controller.signal,
      headers: {
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch (requestError) {
    if (requestError.name === 'AbortError') {
      throw new Error('The request timed out. Please try again.');
    }
    throw new Error('Could not reach the API. Check that FastAPI is running and try again.');
  } finally {
    window.clearTimeout(timeoutId);
  }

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
  getAdminAnalytics(token, days = 7) {
    return request(`/admin/analytics?days=${days}`, { token });
  },
  liveConversationUrl(id) {
    const websocketBase = API_BASE_URL.replace(/^http:/, 'ws:').replace(/^https:/, 'wss:');
    return `${websocketBase}/conversations/${id}/live`;
  },
  getCurrentUser(token) {
    return request('/auth/me', { token });
  },
  getPreferences(token) {
    return request('/preferences', { token });
  },
  updatePreferences(token, preferences) {
    return request('/preferences', { token, method: 'PUT', body: preferences });
  },
  listConversations(token, category = null) {
    const query = category ? `?category=${encodeURIComponent(category)}` : '';
    return request(`/conversations${query}`, { token });
  },
  getConversation(token, id, messageOffset = 0) {
    const query = messageOffset ? `?message_offset=${messageOffset}` : '';
    return request(`/conversations/${id}${query}`, { token });
  },
  createConversation(token, title, category = 'casual') {
    return request('/conversations', { token, method: 'POST', body: { title, category } });
  },
  updateConversationCategory(token, id, category) {
    return request(`/conversations/${id}`, { token, method: 'PATCH', body: { category } });
  },
  rateMessage(token, conversationId, messageId, rating) {
    return request(`/conversations/${conversationId}/messages/${messageId}/feedback`, {
      token,
      method: 'PUT',
      body: { rating },
    });
  },
  sendMessage(token, id, content) {
    return request(`/conversations/${id}/messages`, {
      token,
      timeoutMs: 40000,
      method: 'POST',
      body: { content },
    });
  },
};
