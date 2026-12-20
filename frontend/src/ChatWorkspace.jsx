import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import AdminDashboard from './AdminDashboard.jsx';
import { api } from './api.js';
import PrivacyDisclosure from './PrivacyDisclosure.jsx';

function formatDate(value) {
  const date = new Date(value);
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function createRequestId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (character) => {
    const random = Math.floor(Math.random() * 16);
    const value = character === 'x' ? random : ((random & 0x3) | 0x8);
    return value.toString(16);
  });
}

const markdownComponents = {
  a({ href, title, children }) {
    const safeHref = defaultUrlTransform(href || '');
    if (!safeHref) return <span>{children}</span>;

    const base = typeof window === 'undefined' ? 'https://localhost/' : window.location.href;
    let url;
    try {
      url = new URL(safeHref, base);
    } catch {
      return <span>{children}</span>;
    }
    const external = (url.protocol === 'http:' || url.protocol === 'https:')
      && url.origin !== new URL(base).origin;
    return (
      <a href={safeHref} title={title} {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>
        {children}
      </a>
    );
  },
  pre({ children }) {
    return <pre aria-label="Code block" tabIndex={0}>{children}</pre>;
  },
  table({ children }) {
    return <div aria-label="Scrollable table" className="markdown-table" role="region" tabIndex={0}><table>{children}</table></div>;
  },
  img({ alt }) {
    return alt ? <span>{alt}</span> : null;
  },
};

function Message({ message, assistantName, onRate }) {
  const isAssistant = message.role === 'assistant';
  return (
    <article className={`message ${isAssistant ? 'message-assistant' : 'message-user'}`}>
      <div className={`message-avatar ${isAssistant ? 'assistant-avatar' : 'user-avatar'}`} aria-hidden="true">
        {isAssistant ? '✳' : 'Y'}
      </div>
      <div className="message-body">
        <div className="message-meta">
          <strong>{isAssistant ? assistantName : 'You'}</strong>
          {message.created_at && <time dateTime={message.created_at}>{formatDate(message.created_at)}</time>}
        </div>
        <div className="message-content">
          {isAssistant ? (
            <ReactMarkdown components={markdownComponents} remarkPlugins={[remarkGfm]} skipHtml>
              {message.content || ''}
            </ReactMarkdown>
          ) : (
            <p>{message.content}</p>
          )}
        </div>
        {isAssistant && (
          <div className="message-rating" aria-label={`Rate ${assistantName}'s response`}>
            <span>Helpful?</span>
            {[1, 2, 3, 4, 5].map((rating) => (
              <button
                aria-label={`${rating} out of 5`}
                aria-pressed={message.rating === rating}
                className={message.rating === rating ? 'rating-selected' : ''}
                key={rating}
                onClick={() => void onRate(message, rating)}
                title={`${rating} out of 5`}
                type="button"
              >★</button>
            ))}
            {message.rating && <span className="rating-saved">Saved</span>}
          </div>
        )}
      </div>
    </article>
  );
}

export default function ChatWorkspace({ token, user, onLogout }) {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [activeTitle, setActiveTitle] = useState('New conversation');
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [error, setError] = useState('');
  const [isLoadingHistory, setIsLoadingHistory] = useState(true);
  const [hasOlderMessages, setHasOlderMessages] = useState(false);
  const [isLoadingOlder, setIsLoadingOlder] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [liveStatus, setLiveStatus] = useState('offline');
  const [category, setCategory] = useState('casual');
  const [preferences, setPreferences] = useState({
    preferred_chatbot_name: user.preferred_chatbot_name || 'Nova',
    theme_mode: user.theme_mode || 'light',
  });
  const [preferenceDraft, setPreferenceDraft] = useState(preferences);
  const [isSavingPreferences, setIsSavingPreferences] = useState(false);
  const [showAnalytics, setShowAnalytics] = useState(false);
  const transcriptRef = useRef(null);
  const historyRequestId = useRef(0);
  const scrollAnchorRef = useRef(null);
  const liveSocketRef = useRef(null);

  useEffect(() => {
    document.documentElement.dataset.theme = preferences.theme_mode;
    return () => { delete document.documentElement.dataset.theme; };
  }, [preferences.theme_mode]);

  useEffect(() => {
    let current = true;
    api.getPreferences(token).then((saved) => {
      if (!current) return;
      const next = {
        preferred_chatbot_name: saved.preferred_chatbot_name,
        theme_mode: saved.theme_mode,
      };
      setPreferences(next);
      setPreferenceDraft(next);
    }).catch(handleRequestError);
    return () => { current = false; };
  }, [token]);

  function handleRequestError(requestError) {
    if (requestError.status === 401) {
      onLogout('Your session expired. Sign in again to continue.');
      return;
    }
    setError(requestError.message);
  }

  async function refreshConversations() {
    const items = await api.listConversations(token);
    setConversations(items);
  }

  function appendTurn(turn) {
    const additions = [turn.user_message, turn.assistant_message];
    setMessages((current) => {
      const byId = new Map(current.map((message) => [message.id, message]));
      additions.forEach((message) => byId.set(message.id, message));
      return [...byId.values()].sort((left, right) => (
        new Date(left.created_at).getTime() - new Date(right.created_at).getTime()
      ));
    });
  }

  function disconnectLiveSocket() {
    const state = liveSocketRef.current;
    liveSocketRef.current = null;
    if (state?.connectTimeoutId) window.clearTimeout(state.connectTimeoutId);
    if (state?.pending) {
      const error = new Error('Live chat connection closed.');
      error.sent = state.pending.sent;
      state.pending.reject(error);
      state.pending = null;
    }
    if (state && state.socket.readyState < WebSocket.CLOSING) {
      state.socket.close(1000, 'Conversation changed.');
    }
    setLiveStatus('offline');
  }

  function connectToConversation(conversationId) {
    const current = liveSocketRef.current;
    if (current?.conversationId === conversationId) {
      if (current.ready) return Promise.resolve();
      return current.readyPromise;
    }
    if (current) disconnectLiveSocket();

    let resolveReady;
    let rejectReady;
    const readyPromise = new Promise((resolve, reject) => {
      resolveReady = resolve;
      rejectReady = reject;
    });
    let socket;
    try {
      socket = new WebSocket(api.liveConversationUrl(conversationId));
    } catch {
      const error = new Error('Could not open the live chat connection.');
      error.beforeSend = true;
      rejectReady(error);
      setLiveStatus('offline');
      return readyPromise;
    }

    const state = {
      conversationId,
      socket,
      ready: false,
      readyPromise,
      resolveReady,
      rejectReady,
      pending: null,
      connectTimeoutId: null,
    };
    liveSocketRef.current = state;
    setLiveStatus('connecting');

    socket.addEventListener('open', () => {
      try {
        socket.send(JSON.stringify({ type: 'authenticate', token }));
      } catch {
        const error = new Error('Could not authenticate the live chat connection.');
        error.beforeSend = true;
        state.rejectReady(error);
        socket.close();
      }
    });

    socket.addEventListener('message', (event) => {
      let packet;
      try {
        packet = JSON.parse(event.data);
      } catch {
        return;
      }
      if (packet.type === 'ready') {
        state.ready = true;
        if (state.connectTimeoutId) window.clearTimeout(state.connectTimeoutId);
        setLiveStatus('live');
        state.resolveReady();
        return;
      }
      if (packet.type === 'message' && packet.data) {
        appendTurn(packet.data);
        if (state.pending?.requestId === packet.request_id) {
          const pending = state.pending;
          state.pending = null;
          window.clearTimeout(pending.timeoutId);
          pending.resolve(packet.data);
        }
        return;
      }
      if (packet.type === 'error') {
        const error = new Error(packet.detail || 'The live chat request failed.');
        error.status = packet.status;
        error.definitive = true;
        if (state.pending) {
          const pending = state.pending;
          state.pending = null;
          window.clearTimeout(pending.timeoutId);
          pending.reject(error);
        } else {
          setError(error.message);
        }
      }
    });

    socket.addEventListener('error', () => {
      const error = new Error('The live chat connection is unavailable.');
      error.beforeSend = !state.ready;
      if (liveSocketRef.current === state) liveSocketRef.current = null;
      setLiveStatus('offline');
      if (!state.ready) state.rejectReady(error);
      if (state.pending) {
        error.sent = state.pending.sent;
        const pending = state.pending;
        state.pending = null;
        window.clearTimeout(pending.timeoutId);
        pending.reject(error);
      }
    });

    socket.addEventListener('close', (event) => {
      if (state.connectTimeoutId) window.clearTimeout(state.connectTimeoutId);
      const error = new Error('The live chat connection closed.');
      error.beforeSend = !state.ready;
      if (event.code === 4401) error.status = 401;
      if (event.code === 4403) error.status = 403;
      if (liveSocketRef.current === state) liveSocketRef.current = null;
      setLiveStatus('offline');
      if (!state.ready) state.rejectReady(error);
      if (state.pending) {
        error.sent = state.pending.sent;
        const pending = state.pending;
        state.pending = null;
        window.clearTimeout(pending.timeoutId);
        pending.reject(error);
      }
      if (event.code === 4401) onLogout('Your session expired. Sign in again to continue.');
      if (event.code === 4403) setError('You no longer have access to this conversation.');
    });

    state.connectTimeoutId = window.setTimeout(() => {
      if (state.ready) return;
      const error = new Error('The live chat connection timed out.');
      error.beforeSend = true;
      state.rejectReady(error);
      socket.close();
    }, 10000);

    return readyPromise;
  }

  async function sendLiveMessage(conversationId, content) {
    await connectToConversation(conversationId);
    const state = liveSocketRef.current;
    if (!state?.ready || state.socket.readyState !== WebSocket.OPEN) {
      const error = new Error('The live chat connection is not ready.');
      error.beforeSend = true;
      throw error;
    }

    const requestId = createRequestId();
    return new Promise((resolve, reject) => {
      const pending = {
        requestId,
        resolve,
        reject,
        sent: false,
        timeoutId: window.setTimeout(() => {
          if (state.pending?.requestId !== requestId) return;
          state.pending = null;
          const error = new Error('The live reply timed out. Reopen the conversation to check its saved history.');
          error.sent = true;
          reject(error);
        }, 40000),
      };
      state.pending = pending;
      try {
        state.socket.send(JSON.stringify({ type: 'message', request_id: requestId, content }));
        pending.sent = true;
      } catch {
        state.pending = null;
        window.clearTimeout(pending.timeoutId);
        const error = new Error('The message could not be sent over the live connection.');
        error.beforeSend = true;
        reject(error);
      }
    });
  }

  useEffect(() => () => {
    const state = liveSocketRef.current;
    liveSocketRef.current = null;
    if (state?.socket.readyState < WebSocket.CLOSING) state.socket.close(1000, 'Chat closed.');
  }, []);

  useEffect(() => {
    let isCurrent = true;
    const requestId = ++historyRequestId.current;

    async function restoreLatestConversation() {
      setIsLoadingHistory(true);
      try {
        const items = await api.listConversations(token);
        if (!isCurrent || requestId !== historyRequestId.current) return;
        setConversations(items);

        const latest = items[0];
        if (!latest) {
          setActiveId(null);
          setActiveTitle('New conversation');
          setMessages([]);
          setHasOlderMessages(false);
          return;
        }

        setActiveId(latest.id);
        setActiveTitle(latest.title);
        const detail = await api.getConversation(token, latest.id);
        if (isCurrent && requestId === historyRequestId.current) {
          setMessages(detail.messages);
          setHasOlderMessages(detail.has_more_messages);
          void connectToConversation(latest.id).catch(() => {});
        }
      } catch (requestError) {
        if (isCurrent && requestId === historyRequestId.current) handleRequestError(requestError);
      } finally {
        if (isCurrent && requestId === historyRequestId.current) setIsLoadingHistory(false);
      }
    }

    void restoreLatestConversation();
    return () => { isCurrent = false; };
  }, [token]);

  useLayoutEffect(() => {
    const transcript = transcriptRef.current;
    if (!transcript) return;
    if (scrollAnchorRef.current) {
      const anchor = scrollAnchorRef.current;
      transcript.scrollTop = anchor.top + (transcript.scrollHeight - anchor.height);
      scrollAnchorRef.current = null;
    } else {
      transcript.scrollTop = transcript.scrollHeight;
    }
  }, [messages, isSending]);

  function startNewConversation() {
    setShowAnalytics(false);
    disconnectLiveSocket();
    historyRequestId.current += 1;
    setIsLoadingHistory(false);
    setActiveId(null);
    setActiveTitle('New conversation');
    setCategory('casual');
    setMessages([]);
    setHasOlderMessages(false);
    setError('');
  }

  async function openConversation(conversation) {
    setShowAnalytics(false);
    disconnectLiveSocket();
    const requestId = ++historyRequestId.current;
    setError('');
    setActiveId(conversation.id);
    setActiveTitle(conversation.title);
    setCategory(conversation.category || 'casual');
    setMessages([]);
    setHasOlderMessages(false);
    setIsLoadingHistory(true);
    try {
      const detail = await api.getConversation(token, conversation.id);
      if (requestId === historyRequestId.current) {
        setMessages(detail.messages);
        setHasOlderMessages(detail.has_more_messages);
        void connectToConversation(conversation.id).catch(() => {});
      }
    } catch (requestError) {
      if (requestId === historyRequestId.current) handleRequestError(requestError);
    } finally {
      if (requestId === historyRequestId.current) setIsLoadingHistory(false);
    }
  }

  async function loadOlderMessages() {
    if (!activeId || !hasOlderMessages || isLoadingOlder) return;
    const conversationId = activeId;
    const requestId = historyRequestId.current;
    const transcript = transcriptRef.current;
    if (transcript) scrollAnchorRef.current = { top: transcript.scrollTop, height: transcript.scrollHeight };
    setIsLoadingOlder(true);
    setError('');
    try {
      const detail = await api.getConversation(token, conversationId, messages.length);
      if (requestId === historyRequestId.current && conversationId === activeId) {
        setMessages((current) => [...detail.messages, ...current]);
        setHasOlderMessages(detail.has_more_messages);
      }
    } catch (requestError) {
      scrollAnchorRef.current = null;
      handleRequestError(requestError);
    } finally {
      setIsLoadingOlder(false);
    }
  }

  async function sendMessage(event) {
    event?.preventDefault();
    const content = input.trim();
    if (!content || isSending || isLoadingOlder) return;

    setInput('');
    setError('');
    setIsSending(true);
    let savedTurn = false;
    try {
      let conversationId = activeId;
      if (!conversationId) {
        const title = content.length > 48 ? `${content.slice(0, 48).trimEnd()}…` : content;
        const created = await api.createConversation(token, title || 'New conversation', category);
        conversationId = created.id;
        setActiveId(created.id);
        setActiveTitle(created.title);
      }
      let turn;
      try {
        turn = await sendLiveMessage(conversationId, content);
      } catch (liveError) {
        if (!liveError.beforeSend || liveError.status === 401 || liveError.status === 403) throw liveError;
        setLiveStatus('offline');
        turn = await api.sendMessage(token, conversationId, content);
      }
      savedTurn = true;
      appendTurn(turn);
      try {
        await refreshConversations();
      } catch (requestError) {
        if (requestError.status === 401) handleRequestError(requestError);
        else setError('Your reply was saved, but the conversation list could not refresh.');
      }
    } catch (requestError) {
      if (requestError.sent) {
        setError('The live connection closed after sending. Reopen this conversation to check whether the reply was saved before retrying.');
      } else if (!savedTurn) {
        setInput(content);
        handleRequestError(requestError);
      }
    } finally {
      setIsSending(false);
    }
  }

  async function changeCategory(nextCategory) {
    const previousCategory = category;
    setCategory(nextCategory);
    if (!activeId) return;
    try {
      await api.updateConversationCategory(token, activeId, nextCategory);
      setConversations((items) => items.map((item) => item.id === activeId ? { ...item, category: nextCategory } : item));
    } catch (requestError) {
      setCategory(previousCategory);
      handleRequestError(requestError);
    }
  }

  async function savePreferences(event) {
    event.preventDefault();
    setIsSavingPreferences(true);
    try {
      const saved = await api.updatePreferences(token, preferenceDraft);
      const next = {
        preferred_chatbot_name: saved.preferred_chatbot_name,
        theme_mode: saved.theme_mode,
      };
      setPreferences(next);
      setPreferenceDraft(next);
    } catch (requestError) {
      handleRequestError(requestError);
    } finally {
      setIsSavingPreferences(false);
    }
  }

  async function rateMessage(message, rating) {
    if (!activeId) return;
    setMessages((current) => current.map((item) => item.id === message.id ? { ...item, rating } : item));
    try {
      const saved = await api.rateMessage(token, activeId, message.id, rating);
      setMessages((current) => current.map((item) => item.id === saved.id ? saved : item));
    } catch (requestError) {
      handleRequestError(requestError);
    }
  }

  function handleComposerKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void sendMessage();
    }
  }

  return (
    <main className={`chat-layout ${preferences.theme_mode === 'dark' ? 'theme-dark' : ''}`}>
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark small-mark" aria-hidden="true">✳</div>
          <div><strong>{preferences.preferred_chatbot_name}</strong><span>AI assistant</span></div>
        </div>
        <button className="new-chat-button" disabled={isSending || isLoadingOlder} onClick={startNewConversation} type="button">
          <span aria-hidden="true">＋</span> New conversation
        </button>
        {user.is_admin && (
          <button className="admin-nav-button" onClick={() => setShowAnalytics(true)} type="button">
            <span aria-hidden="true">▥</span> Usage analytics
          </button>
        )}
        <div className="sidebar-section-title">YOUR CHATS</div>
        <div className="conversation-list" aria-label="Your conversations">
          {isLoadingHistory && conversations.length === 0 && <p className="sidebar-empty">Loading conversations…</p>}
          {!isLoadingHistory && conversations.length === 0 && <p className="sidebar-empty">Your conversations will appear here.</p>}
          {conversations.map((conversation) => (
            <button
              aria-current={activeId === conversation.id ? 'page' : undefined}
              className={`conversation-item ${activeId === conversation.id ? 'conversation-active' : ''}`}
              key={conversation.id}
              disabled={isSending || isLoadingOlder}
              onClick={() => void openConversation(conversation)}
              type="button"
            >
              <span className="conversation-icon" aria-hidden="true">◷</span>
              <span className="conversation-copy"><strong>{conversation.title}</strong><small>{formatDate(conversation.updated_at)}</small></span>
            </button>
          ))}
        </div>
        <div className="sidebar-account">
          <div className="account-avatar" aria-hidden="true">{user.email.slice(0, 1).toUpperCase()}</div>
          <span className="account-email" title={user.email}>{user.email}</span>
          <button aria-label="Sign out" className="logout-button" onClick={() => onLogout()} title="Sign out" type="button">↪</button>
        </div>
      </aside>

      <section className="chat-main" aria-label="Chat">
        <header className="chat-header">
          <div><span className="online-indicator" /> <strong>{showAnalytics ? 'Usage analytics' : activeTitle}</strong></div>
          {showAnalytics ? (
            <button className="analytics-back-button" onClick={() => setShowAnalytics(false)} type="button">Back to chat</button>
          ) : <div className="chat-header-actions">
            <label className="category-control">Category
              <select aria-label="Chat category" onChange={(event) => void changeCategory(event.target.value)} value={category}>
                <option value="casual">Casual</option>
                <option value="professional">Professional</option>
                <option value="creative">Creative</option>
              </select>
            </label>
            <details className="preferences-menu">
              <summary>Preferences</summary>
              <form onSubmit={savePreferences}>
                <label>Assistant name
                  <input maxLength={40} onChange={(event) => setPreferenceDraft((current) => ({ ...current, preferred_chatbot_name: event.target.value }))} value={preferenceDraft.preferred_chatbot_name} />
                </label>
                <label>Appearance
                  <select onChange={(event) => setPreferenceDraft((current) => ({ ...current, theme_mode: event.target.value }))} value={preferenceDraft.theme_mode}>
                    <option value="light">Light</option>
                    <option value="dark">Dark</option>
                  </select>
                </label>
                <button disabled={isSavingPreferences || !preferenceDraft.preferred_chatbot_name.trim()} type="submit">
                  {isSavingPreferences ? 'Saving…' : 'Save preferences'}
                </button>
              </form>
            </details>
            <span aria-live="polite" className={`live-badge live-${liveStatus}`} role="status"><span />{liveStatus === 'live' ? 'LIVE' : liveStatus === 'connecting' ? 'CONNECTING' : 'HTTP FALLBACK'}</span>
          </div>}
        </header>

        {showAnalytics ? <AdminDashboard token={token} /> : <>
        <PrivacyDisclosure compact />
        <div className="transcript" ref={transcriptRef} role="log" aria-live="polite" aria-relevant="additions text">
          {hasOlderMessages && !isLoadingHistory && (
            <button className="load-older-button" disabled={isLoadingOlder || isSending} onClick={() => void loadOlderMessages()} type="button">
              {isLoadingOlder ? 'Loading older messages…' : 'Load older messages'}
            </button>
          )}
          {isLoadingHistory && activeId && <p className="transcript-status">Loading conversation…</p>}
          {!isLoadingHistory && messages.length === 0 && (
            <div className="welcome-state">
              <div className="welcome-orbit" aria-hidden="true"><span>✳</span></div>
              <p className="eyebrow">A LITTLE SPACE TO THINK</p>
              <h1>What’s on your mind?</h1>
              <p className="welcome-copy">Ask a question, explore an idea, or start with one of these.</p>
              <div className="suggestion-list">
                {['Help me plan a focused week', 'Explain a tricky concept simply', 'Give me ideas for a side project'].map((suggestion) => (
                  <button key={suggestion} onClick={() => setInput(suggestion)} type="button">{suggestion}<span aria-hidden="true">↗</span></button>
                ))}
              </div>
            </div>
          )}
          {messages.map((message) => <Message assistantName={preferences.preferred_chatbot_name} key={message.id} message={message} onRate={rateMessage} />)}
          {isSending && <div className="typing-indicator"><span /><span /><span /><span>{preferences.preferred_chatbot_name} is thinking</span></div>}
        </div>

        {error && <div className="chat-error" role="alert">{error}</div>}
        <form className="composer-wrap" onSubmit={sendMessage}>
          <label className="sr-only" htmlFor="message-input">Message Nova</label>
          <textarea
            id="message-input"
            onChange={(event) => setInput(event.target.value)}
            disabled={isSending || isLoadingOlder}
            onKeyDown={handleComposerKeyDown}
            placeholder="Message Nova…"
            rows={1}
            value={input}
          />
          <div className="composer-footer">
            <span>Enter to send · Shift + Enter for a new line</span>
            <button aria-label="Send message" className="send-button" disabled={!input.trim() || isSending || isLoadingOlder} type="submit">
              {isSending ? <span className="send-spinner" /> : <span aria-hidden="true">↑</span>}
            </button>
          </div>
        </form>
        <p className="privacy-note">Nova can make mistakes. Check important information.</p>
        </>}
      </section>
    </main>
  );
}
