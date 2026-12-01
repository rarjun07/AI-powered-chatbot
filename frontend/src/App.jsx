import React from 'react';

export default function App() {
  return (
    <main className="page-shell">
      <section className="welcome-card" aria-labelledby="page-title">
        <div className="brand-mark" aria-hidden="true">✦</div>
        <p className="eyebrow">INTERNSHIP PROJECT · DAY 1</p>
        <h1 id="page-title">Your AI chat starts here.</h1>
        <p className="intro">
          The project foundation is ready. Next, we’ll connect the API and
          PostgreSQL, then build the conversation experience one checkpoint at a time.
        </p>
        <div className="status-row"><span className="status-dot" /> Project setup in progress</div>
      </section>
    </main>
  );
}
