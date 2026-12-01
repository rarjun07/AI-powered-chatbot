import { useState } from 'react';
import AuthScreen from './AuthScreen.jsx';
import ChatWorkspace from './ChatWorkspace.jsx';

export default function App() {
  const [session, setSession] = useState(null);

  if (!session) {
    return <AuthScreen onAuthenticated={setSession} />;
  }

  return (
    <ChatWorkspace
      onLogout={() => setSession(null)}
      token={session.access_token}
      user={session.user}
    />
  );
}
