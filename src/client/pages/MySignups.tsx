import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiGet, apiDelete } from '../api.js';
import { useAuth } from '../auth/AuthContext.js';

interface SignupEvent {
  id: string;
  name: string;
  status: string;
}

interface Signup {
  id: string;
  eventId: string;
  role: 'COMPETITOR' | 'JUDGE';
  isTeam?: boolean;
  teamName?: string;
  teamMembers?: string[];
  chapter?: string | null;
  timeSlot?: string | null;
  room?: string | null;
  event: SignupEvent;
}

interface CompetitorPlacement {
  eventId: string;
  eventName: string;
  room?: string | null;
  timeSlot?: string | null;
  judgeName?: string | null;
  teamName?: string | null;
}

interface JudgePlacement {
  eventId: string;
  eventName: string;
  room?: string | null;
  timeSlot?: string | null;
  competitorName?: string | null;
  teamName?: string | null;
}

interface AssignmentsResponse {
  asCompetitor: CompetitorPlacement[];
  asJudge: JudgePlacement[];
}

export function MySignups() {
  const { user } = useAuth();
  const [signups, setSignups] = useState<Signup[]>([]);
  const [assignments, setAssignments] = useState<AssignmentsResponse>({ asCompetitor: [], asJudge: [] });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([apiGet<Signup[]>('/signups/me'), apiGet<AssignmentsResponse>('/assignments/me')])
      .then(([s, a]) => {
        setSignups(s);
        setAssignments(a);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const handleCancel = async (id: string) => {
    if (!confirm('Are you sure you want to cancel this signup?')) return;
    await apiDelete(`/signups/${id}`);
    setSignups((prev) => prev.filter((s) => s.id !== id));
  };

  if (loading) {
    return <div className="centered">Loading…</div>;
  }

  return (
    <div>
      <h2>My signups & schedule</h2>

      {user?.judgeRequested && (
        <div className="card info-card" style={{ marginBottom: '1.5rem' }}>
          <p>
            Your judge volunteer request is pending administrator approval. Once approved, you can sign up to judge events and enter scores.
          </p>
        </div>
      )}

      {/* My Event Signups */}
      <div className="card" style={{ marginBottom: '1.5rem' }}>
        <h3>My Event Signups</h3>
        {signups.length === 0 ? (
          <p className="muted">You have no signups yet.</p>
        ) : (
          <ul className="signup-list">
            {signups.map((s) => (
              <li key={s.id} className="signup-item">
                <div className="signup-header">
                  <Link to={`/events/${s.eventId}`}>{s.event.name}</Link>
                  <span className={`badge badge-${s.event.status.toLowerCase()}`}>{s.event.status}</span>
                  <span className={`badge role-badge`}>{s.role === 'COMPETITOR' ? 'Competitor' : 'Judge'}</span>
                </div>

                {s.isTeam && (
                  <div className="signup-team">
                    <p><strong>Team:</strong> {s.teamName}</p>
                    {s.teamMembers && s.teamMembers.length > 0 && (
                      <ul className="team-members">
                        {s.teamMembers.map((m, i) => (
                          <li key={i}>{m}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {s.chapter && <p className="muted">Chapter: {s.chapter}</p>}

                {(s.timeSlot || s.room) && (
                  <p className="muted">
                    {s.timeSlot && <span>{s.timeSlot}</span>}
                    {s.timeSlot && s.room && ' · '}
                    {s.room && <span>Room: {s.room}</span>}
                  </p>
                )}

                {s.event.status === 'OPEN' && (
                  <button className="secondary" onClick={() => void handleCancel(s.id)}>
                    Cancel signup
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* My Schedule & Assignments */}
      <div className="card">
        <h3>My Schedule & Assignments</h3>

        {assignments.asCompetitor.length > 0 && (
          <div style={{ marginBottom: '1rem' }}>
            <h4>As Competitor</h4>
            <ul className="assignment-list">
              {assignments.asCompetitor.map((p, i) => (
                <li key={i} className="assignment-item">
                  <strong>{p.eventName}</strong>
                  {(p.room || p.timeSlot) && (
                    <span className="muted">
                      {' '}— {p.timeSlot}{p.timeSlot && p.room ? ' · ' : ''}{p.room}
                    </span>
                  )}
                  {p.judgeName && <p className="muted">Judge: {p.judgeName}</p>}
                  {p.teamName && <p className="muted">Team: {p.teamName}</p>}
                </li>
              ))}
            </ul>
          </div>
        )}

        {assignments.asJudge.length > 0 && (
          <div>
            <h4>As Judge</h4>
            <ul className="assignment-list">
              {assignments.asJudge.map((p, i) => (
                <li key={i} className="assignment-item">
                  <strong>{p.eventName}</strong>
                  {(p.room || p.timeSlot) && (
                    <span className="muted">
                      {' '}— {p.timeSlot}{p.timeSlot && p.room ? ' · ' : ''}{p.room}
                    </span>
                  )}
                  {p.competitorName && <p className="muted">Competing: {p.competitorName}</p>}
                  {p.teamName && <p className="muted">Team: {p.teamName}</p>}
                </li>
              ))}
            </ul>
            <Link to="/judge" style={{ display: 'inline-block', marginTop: '0.5rem' }}>Go to scoring →</Link>
          </div>
        )}

        {assignments.asCompetitor.length === 0 && assignments.asJudge.length === 0 && (
          <p className="muted">No scheduled assignments yet.</p>
        )}
      </div>
    </div>
  );
}
