import { useEffect, useState } from 'react';
import AuthScreen from './AuthScreen.jsx';
import ChatWorkspace from './ChatWorkspace.jsx';
import { api } from './api.js';

const SESSION_KEY = 'chatbot_access_token';

export default function App() {
  const [session, setSession] = useState(null);
  const [isRestoringSession, setIsRestoringSession] = useState(true);
  const [authNotice, setAuthNotice] = useState('');

  useEffect(() => {
    const token = window.sessionStorage.getItem(SESSION_KEY);
    if (!token) {
      setIsRestoringSession(false);
      return undefined;
    }

    let isCurrent = true;
    api.getCurrentUser(token)
      .then((user) => {
        if (isCurrent) setSession({ access_token: token, user });
      })
      .catch((error) => {
        if (!isCurrent) return;
        if (error.status === 401) {
          window.sessionStorage.removeItem(SESSION_KEY);
          setAuthNotice('Your session expired. Sign in again to continue.');
        } else {
          setAuthNotice('We could not verify the saved session. Please sign in to reconnect.');
        }
      })
      .finally(() => {
        if (isCurrent) setIsRestoringSession(false);
      });

    return () => { isCurrent = false; };
  }, []);

  function handleAuthenticated(nextSession) {
    window.sessionStorage.setItem(SESSION_KEY, nextSession.access_token);
    setSession(nextSession);
    setAuthNotice('');
  }

  function handleLogout(notice = '') {
    window.sessionStorage.removeItem(SESSION_KEY);
    setSession(null);
    setAuthNotice(notice);
  }

  if (isRestoringSession) {
    return (
      <main className="session-restore" aria-live="polite">
        <span className="restore-spinner" aria-hidden="true" />
        <p>Restoring your chat…</p>
      </main>
    );
  }

  if (!session) {
    return <AuthScreen initialNotice={authNotice} onAuthenticated={handleAuthenticated} />;
  }

  return (
    <ChatWorkspace
      onLogout={handleLogout}
      token={session.access_token}
      user={session.user}
    />
  );
}
