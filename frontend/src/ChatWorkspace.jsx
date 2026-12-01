import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api } from './api.js';

function formatDate(value) {
  const date = new Date(value);
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function Message({ message }) {
  const isAssistant = message.role === 'assistant';
  return (
    <article className={`message ${isAssistant ? 'message-assistant' : 'message-user'}`}>
      <div className={`message-avatar ${isAssistant ? 'assistant-avatar' : 'user-avatar'}`} aria-hidden="true">
        {isAssistant ? '✳' : 'Y'}
      </div>
      <div className="message-body">
        <div className="message-meta">
          <strong>{isAssistant ? 'Nova' : 'You'}</strong>
          {message.created_at && <time dateTime={message.created_at}>{formatDate(message.created_at)}</time>}
        </div>
        <p>{message.content}</p>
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
  const transcriptRef = useRef(null);
  const historyRequestId = useRef(0);
  const scrollAnchorRef = useRef(null);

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
    historyRequestId.current += 1;
    setIsLoadingHistory(false);
    setActiveId(null);
    setActiveTitle('New conversation');
    setMessages([]);
    setHasOlderMessages(false);
    setError('');
  }

  async function openConversation(conversation) {
    const requestId = ++historyRequestId.current;
    setError('');
    setActiveId(conversation.id);
    setActiveTitle(conversation.title);
    setMessages([]);
    setHasOlderMessages(false);
    setIsLoadingHistory(true);
    try {
      const detail = await api.getConversation(token, conversation.id);
      if (requestId === historyRequestId.current) {
        setMessages(detail.messages);
        setHasOlderMessages(detail.has_more_messages);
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
        const created = await api.createConversation(token, title || 'New conversation');
        conversationId = created.id;
        setActiveId(created.id);
        setActiveTitle(created.title);
      }
      const turn = await api.sendMessage(token, conversationId, content);
      savedTurn = true;
      setMessages((current) => [...current, turn.user_message, turn.assistant_message]);
      try {
        await refreshConversations();
      } catch (requestError) {
        if (requestError.status === 401) handleRequestError(requestError);
        else setError('Your reply was saved, but the conversation list could not refresh.');
      }
    } catch (requestError) {
      if (!savedTurn) setInput(content);
      handleRequestError(requestError);
    } finally {
      setIsSending(false);
    }
  }

  function handleComposerKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void sendMessage();
    }
  }

  return (
    <main className="chat-layout">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark small-mark" aria-hidden="true">✳</div>
          <div><strong>Nova</strong><span>AI assistant</span></div>
        </div>
        <button className="new-chat-button" disabled={isSending || isLoadingOlder} onClick={startNewConversation} type="button">
          <span aria-hidden="true">＋</span> New conversation
        </button>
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
          <div><span className="online-indicator" /> <strong>{activeTitle}</strong></div>
          <span className="model-label">AI ASSISTANT</span>
        </header>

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
          {messages.map((message) => <Message key={message.id} message={message} />)}
          {isSending && <div className="typing-indicator"><span /><span /><span /><span>Nova is thinking</span></div>}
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
      </section>
    </main>
  );
}
