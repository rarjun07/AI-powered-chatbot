import { useEffect, useState } from 'react';
import { api } from './api.js';

const emptyMetrics = [
  ['Users', 'total_users', 'registered accounts'],
  ['Active users', 'active_users', 'in selected period'],
  ['Conversations', 'total_conversations', 'saved chats'],
  ['Messages', 'messages_in_period', 'in selected period'],
];

function formatNumber(value) {
  return new Intl.NumberFormat().format(value ?? 0);
}

export default function AdminDashboard({ token }) {
  const [days, setDays] = useState(7);
  const [analytics, setAnalytics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError('');
    api.getAdminAnalytics(token, days)
      .then((result) => { if (current) setAnalytics(result); })
      .catch((requestError) => { if (current) setError(requestError.message); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [days, token]);

  const maxMessages = Math.max(1, ...(analytics?.daily_usage || []).map((item) => item.messages));

  return (
    <section aria-label="Admin analytics" className="admin-dashboard">
      <div className="analytics-heading">
        <div>
          <p className="eyebrow">OVERVIEW</p>
          <h1>Usage analytics</h1>
          <p>Aggregate activity and assistant performance.</p>
        </div>
        <label className="analytics-period">Period
          <select onChange={(event) => setDays(Number(event.target.value))} value={days}>
            <option value={7}>Last 7 days</option>
            <option value={14}>Last 14 days</option>
            <option value={30}>Last 30 days</option>
          </select>
        </label>
      </div>

      {error && <p className="analytics-error" role="alert">{error}</p>}
      {loading && !analytics && <p className="analytics-loading" role="status">Loading analytics…</p>}
      {analytics && (
        <>
          <div aria-busy={loading} className="analytics-grid">
            {emptyMetrics.map(([label, key, hint]) => (
              <article className="analytics-card" key={key}>
                <span>{label}</span>
                <strong>{formatNumber(analytics[key])}</strong>
                <small>{hint}</small>
              </article>
            ))}
          </div>

          <div className="analytics-grid analytics-grid-performance">
            <article className="analytics-card">
              <span>Average AI response</span>
              <strong>{analytics.average_ai_response_ms == null ? '—' : `${formatNumber(Math.round(analytics.average_ai_response_ms))} ms`}</strong>
              <small>uncached replies in selected period</small>
            </article>
            <article className="analytics-card">
              <span>Cache hits</span>
              <strong>{formatNumber(analytics.cache_hits)}</strong>
              <small>reused AI replies in selected period</small>
            </article>
            <article className="analytics-card">
              <span>Average rating</span>
              <strong>{analytics.average_rating == null ? '—' : `${analytics.average_rating} / 5`}</strong>
              <small>{formatNumber(analytics.rated_responses)} rated replies</small>
            </article>
            <article className="analytics-card">
              <span>New accounts</span>
              <strong>{formatNumber(analytics.new_users)}</strong>
              <small>in selected period</small>
            </article>
          </div>

          <section aria-label="Daily messages" className="activity-card">
            <div className="activity-heading">
              <div><h2>Daily activity</h2><p>New accounts, chats, and messages</p></div>
              <span>{formatNumber(analytics.messages_in_period)} messages</span>
            </div>
            <div className="activity-chart" style={{ gridTemplateColumns: `repeat(${analytics.daily_usage.length}, minmax(14px, 1fr))` }}>
              {analytics.daily_usage.map((item) => (
                <div className="activity-column" key={item.date} title={`${item.date}: ${item.messages} messages, ${item.conversations} chats, ${item.new_users} new accounts`}>
                  <span className="activity-value">{item.messages}</span>
                  <div className="activity-bar-track"><span style={{ height: `${Math.max(4, (item.messages / maxMessages) * 100)}%` }} /></div>
                  <time dateTime={item.date}>{new Date(`${item.date}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short' })}</time>
                </div>
              ))}
            </div>
            <p className="activity-footnote">Daily active users: {formatNumber(analytics.active_users)} across the selected period.</p>
          </section>
          <p className="analytics-note">This dashboard shows aggregate counts and contains no message text or account email addresses.</p>
        </>
      )}
    </section>
  );
}
