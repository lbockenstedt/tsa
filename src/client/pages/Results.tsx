import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { apiGet } from '../api.js';
import { useAuth } from '../auth/AuthContext.js';

interface ResultRow {
  id: number;
  rank: number;
  totalScore: number;
  competitor: { id: number; name: string };
  signup?: {
    isTeam: boolean;
    teamName: string | null;
    teamMembers: string[];
    chapter: string | null;
  } | null;
}

export function Results() {
  const { id } = useParams();
  const [results, setResults] = useState<ResultRow[]>([]);
  const [eventName, setEventName] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const { user } = useAuth();

  useEffect(() => {
    if (!id) return;
    Promise.all([
      apiGet<ResultRow[]>(`/results/event/${id}`),
      apiGet<{ name: string; participationMode: string }>(`/events/${id}`)
    ])
      .then(([resultsData, eventData]) => {
        setResults(resultsData);
        setEventName(eventData.name);
      })
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load results'))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) return <p className="subtle">Loading…</p>;
  if (error) return <p className="error">{error}</p>;
  if (results.length === 0) return <p className="subtle">No results published yet. An admin must compute results after scores are entered.</p>;

  const medal = (rank: number) => (rank === 1 ? '🥇' : rank === 2 ? '🥈' : rank === 3 ? '🥉' : '');

  return (
    <div>
      <div className="row no-print">
        <Link to={`/events/${id}`} className="secondary">← Back to event</Link>
        <button type="button" className="secondary" onClick={() => window.print()}>Print results</button>
        {user?.role === 'ADMIN' && (
          <a href={`/api/results/event/${id}/export.csv`} download>
            <button type="button" className="secondary">Export CSV</button>
          </a>
        )}
      </div>
      <h2>{eventName}</h2>
      <table>
        <thead><tr><th>Rank</th><th>Competitor / Team</th><th>Chapter</th><th>Total score</th></tr></thead>
        <tbody>
          {results.map((r) => (
            <tr key={r.id}>
              <td>{medal(r.rank)} {r.rank}</td>
              <td>
                {r.signup?.isTeam && r.signup.teamName ? (
                  <>
                    <strong>{r.signup.teamName}</strong> <span className="badge">Team</span>
                    <div className="meta">{r.signup.teamMembers.length > 0 ? r.signup.teamMembers.join(', ') : r.competitor.name}</div>
                  </>
                ) : (
                  r.competitor.name
                )}
              </td>
              <td>{r.signup?.chapter || '—'}</td>
              <td>{r.totalScore.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
