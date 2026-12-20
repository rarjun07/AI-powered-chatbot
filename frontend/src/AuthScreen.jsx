import { useState } from 'react';
import { api } from './api.js';
import PrivacyDisclosure from './PrivacyDisclosure.jsx';

export default function AuthScreen({ initialNotice = '', onAuthenticated }) {
  const [mode, setMode] = useState('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(initialNotice);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const isRegistering = mode === 'register';

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');
    setIsSubmitting(true);
    try {
      const session = await api.authenticate(mode, { email, password });
      if (isRegistering) {
        setMode('login');
        setPassword('');
        setNotice(session.detail);
      } else {
        onAuthenticated(session);
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  function switchMode(nextMode) {
    setMode(nextMode);
    setError('');
    setNotice('');
  }

  return (
    <main className="auth-shell">
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="brand-mark" aria-hidden="true">✳</div>
        <p className="eyebrow">YOUR PERSONAL AI SPACE</p>
        <h1 id="auth-title">{isRegistering ? 'Create your account' : 'Welcome back'}</h1>
        <p className="auth-subtitle">
          {isRegistering ? 'Start a conversation with your AI assistant.' : 'Sign in to pick up where your ideas begin.'}
        </p>
        {notice && <p className="auth-notice" role="status">{notice}</p>}
        <PrivacyDisclosure />
        <form className="auth-form" onSubmit={handleSubmit}>
          <label htmlFor="email">Email address</label>
          <input
            autoComplete="email"
            id="email"
            name="email"
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            required
            type="email"
            value={email}
          />
          <label htmlFor="password">Password</label>
          <input
            autoComplete={isRegistering ? 'new-password' : 'current-password'}
            id="password"
            minLength={isRegistering ? 8 : undefined}
            name="password"
            onChange={(event) => setPassword(event.target.value)}
            placeholder={isRegistering ? 'At least 8 characters' : 'Enter your password'}
            required
            type="password"
            value={password}
          />
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="primary-button auth-submit" disabled={isSubmitting} type="submit">
            {isSubmitting ? 'Connecting…' : isRegistering ? 'Create account' : 'Sign in'}
            {!isSubmitting && <span aria-hidden="true">↗</span>}
          </button>
        </form>
        <p className="auth-switch">
          {isRegistering ? 'Already have an account?' : 'New to AI Chatbot?'}{' '}
          <button className="text-button" onClick={() => switchMode(isRegistering ? 'login' : 'register')} type="button">
            {isRegistering ? 'Sign in' : 'Create an account'}
          </button>
        </p>
      </section>
    </main>
  );
}
