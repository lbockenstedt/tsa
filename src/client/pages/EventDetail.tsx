import { useEffect, useState } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { apiGet, apiPost, apiPatch, apiDelete } from '../api.js';
import { useAuth } from '../auth/AuthContext.js';
import { AssignmentsPanel, AdminScoresPanel, type AssignmentItem } from '../components/AdminEventPanels.js';

interface TimeSlot { id: number; startsAt: string; endsAt: string; capacity: number; room: string; }
interface Rubric { id: number; criteria: { name: string; maxScore: number; weight: number }[]; }
interface EventDetail {
  id: number; name: string; description: string; location: string;
  startsAt: string; endsAt: string; signupClosesAt: string; status: string;
  rubric: Rubric | null; timeSlots: TimeSlot[];
  participationMode: 'INDIVIDUAL' | 'TEAM' | 'BOTH';
  maxTeamSize: number;
}

interface Signup {
  id: number; role: string; approved?: boolean;
  user: { id: number; name: string; email: string };
  timeSlot: TimeSlot | null;
  isTeam: boolean;
  teamName: string | null;
  teamMembers: string[];
  chapter: string | null;
}

export function EventDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [event, setEvent] = useState<EventDetail | null>(null);
  const [signups, setSignups] = useState<Signup[]>([]);
  const [assignments, setAssignments] = useState<AssignmentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [slotId, setSlotId] = useState<number | ''>('');
  const [busy, setBusy] = useState(false);

  // Team signup state
  const [isTeam, setIsTeam] = useState<boolean>(false);
  const [teamName, setTeamName] = useState('');
  const [teamMembersText, setTeamMembersText] = useState('');
  const [chapter, setChapter] = useState('');

  const load = () => {
    if (!id) return;
    setLoading(true);
    Promise.all([
      apiGet<EventDetail>(`/events/${id}`),
      apiGet<Signup[]>(`/signups/event/${id}`),
      apiGet<AssignmentItem[]>(`/assignments/event/${id}`).catch(() => [] as AssignmentItem[]),
    ])
      .then(([e, s, a]) => {
        setEvent(e);
        setSignups(s);
        setAssignments(a);

        // Initialize team signup state based on participation mode
        if (e.participationMode === 'TEAM') {
          setIsTeam(true);
        } else if (e.participationMode === 'INDIVIDUAL') {
          setIsTeam(false);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load event'))
      .finally(() => setLoading(false));
  };

  useEffect(load, [id]);

  // Initialize chapter from user when event loads
  useEffect(() => {
    if (event && user?.chapter != null) {
      setChapter(user.chapter);
    }
  }, [event, user]);

  if (loading) return <p className="subtle">Loading…</p>;
  if (!event) return <p className="error">{error || 'Event not found'}</p>;

  const competitorSignups = signups.filter((s) => s.role === 'COMPETITOR');
  const judgeSignups = signups.filter((s) => s.role === 'JUDGE');

  const canJudge = user?.role === 'JUDGE' || user?.role === 'ADMIN';

  const signup = async (role: 'JUDGE' | 'COMPETITOR') => {
    setError('');
    setNotice('');
    setBusy(true);
    try {
      if (role === 'COMPETITOR') {
        const teamMembers = isTeam || event.participationMode === 'TEAM'
          ? teamMembersText.split(',').map((m) => m.trim()).filter(Boolean).slice(0, event.maxTeamSize)
          : [];
        await apiPost('/signups', {
          eventId: event.id,
          role,
          timeSlotId: Number(slotId),
          isTeam: isTeam || event.participationMode === 'TEAM',
          teamName: (isTeam || event.participationMode === 'TEAM') ? teamName : undefined,
          teamMembers,
          chapter: chapter || undefined,
        });
      } else {
        await apiPost('/signups', { eventId: event.id, role, timeSlotId: undefined });
      }
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Signup failed');
    } finally {
      setBusy(false);
    }
  };

  const closeSignups = async () => {
    setBusy(true);
    try { await apiPatch(`/events/${event.id}/close`); load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Failed'); }
    finally { setBusy(false); }
  };

  const runAssignment = async () => {
    setBusy(true);
    try { await apiPost(`/assignments/event/${event.id}/run`); load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Assignment failed'); }
    finally { setBusy(false); }
  };

  const computeResults = async () => {
    setBusy(true);
    setError('');
    try {
      await apiPost(`/results/event/${event.id}/compute`);
      load();
      setNotice('Results computed and event finalized.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed');
    } finally {
      setBusy(false);
    }
  };

  const deleteEvent = async () => {
    if (!window.confirm(`Are you sure you want to permanently delete "${event.name}"? This cannot be undone.`)) return;
    setBusy(true);
    try {
      await apiDelete(`/events/${event.id}`);
      navigate('/events');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to delete event');
      setBusy(false);
    }
  };

  const participationBadge = () => {
    if (event.participationMode === 'INDIVIDUAL') return <span className="badge">Individual only</span>;
    if (event.participationMode === 'TEAM') return <span className="badge">Team only (max {event.maxTeamSize})</span>;
    return <span className="badge">Individual & Team (max {event.maxTeamSize})</span>;
  };

  const showTeamInputs = isTeam || event.participationMode === 'TEAM';

  const approvedJudges = judgeSignups.filter((j) => j.approved !== false).map((j) => ({ id: j.user.id, name: j.user.name }));

  return (
    <div>
      <h2>{event.name}</h2>
      <div className="meta">
        {new Date(event.startsAt).toLocaleString()} – {new Date(event.endsAt).toLocaleString()} · {event.location || 'TBD'}
      </div>
      <p>{event.description}</p>
      <p className="meta">
        Signups close {new Date(event.signupClosesAt).toLocaleString()} ·{' '}
        <span className="badge">{event.status}</span> · {participationBadge()}
      </p>
      {error && <p className="error">{error}</p>}
      {notice && <p className="subtle" style={{ color: 'green' }}>{notice}</p>}

      {event.status === 'OPEN' && (
        <div className="card">
          <h3>Sign up</h3>
          <div className="col">
            <label>
              Sign up as a competitor — choose a time slot:
              <select value={slotId} onChange={(e) => setSlotId(e.target.value ? Number(e.target.value) : '')}>
                <option value="">Select a slot…</option>
                {event.timeSlots.map((s) => {
                  const taken = competitorSignups.filter((c) => c.timeSlot?.id === s.id).length;
                  return (
                    <option key={s.id} value={s.id} disabled={taken >= s.capacity}>
                      {new Date(s.startsAt).toLocaleString()} · {s.room} ({taken}/{s.capacity})
                    </option>
                  );
                })}
              </select>
            </label>

            {event.participationMode === 'BOTH' && (
              <label>
                Entry type:
                <select value={isTeam ? 'team' : 'individual'} onChange={(e) => setIsTeam(e.target.value === 'team')}>
                  <option value="individual">Individual</option>
                  <option value="team">Team</option>
                </select>
              </label>
            )}

            {showTeamInputs && (
              <>
                <label>
                  Team name:
                  <input type="text" value={teamName} onChange={(e) => setTeamName(e.target.value)} required />
                </label>
                <label>
                  Team members (comma-separated, up to {event.maxTeamSize}):
                  <input
                    type="text"
                    value={teamMembersText}
                    onChange={(e) => setTeamMembersText(e.target.value)}
                    placeholder={`e.g. Alice, Bob${event.maxTeamSize > 2 ? ', Carol' : ''}`}
                  />
                </label>
              </>
            )}

            <label>
              School / Chapter:
              <input type="text" value={chapter} onChange={(e) => setChapter(e.target.value)} placeholder="Optional" />
            </label>

            <div className="muted-btn-row">
              <button disabled={busy || !slotId || (showTeamInputs && (!teamName.trim() || !teamMembersText.trim()))} onClick={() => signup('COMPETITOR')}>Sign up to compete</button>
              {canJudge ? (
                <button className="secondary" disabled={busy} onClick={() => signup('JUDGE')}>Sign up to judge</button>
              ) : (
                <>
                  <button className="secondary" disabled={busy} onClick={() => signup('JUDGE')}>Sign up to judge</button>
                  <p className="subtle">Judge signups require admin authorization — admins will be notified by email.</p>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      <div className="card">
        <h3>Time slots</h3>
        <ul className="slots">
          {event.timeSlots.map((s) => {
            const taken = competitorSignups.filter((c) => c.timeSlot?.id === s.id).length;
            return (
              <li key={s.id}>
                {new Date(s.startsAt).toLocaleString()} – {new Date(s.endsAt).toLocaleString()} · {s.room}
                {' '}<span className="badge">{taken}/{s.capacity} competitors</span>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="card">
        <h3>Rubric</h3>
        {event.rubric ? (
          <table>
            <thead><tr><th>Criterion</th><th>Max</th><th>Weight</th></tr></thead>
            <tbody>
              {event.rubric.criteria.map((c) => (
                <tr key={c.name}><td>{c.name}</td><td>{c.maxScore}</td><td>{c.weight}</td></tr>
              ))}
            </tbody>
          </table>
        ) : <p className="subtle">No rubric.</p>}
      </div>

      <div className="card">
        <h3>Signups</h3>
        {user?.role === 'ADMIN' && (
          <a className="no-print" href={'/api/signups/event/' + event.id + '/export.csv'} download>
            <button type="button" className="secondary">Export Signups CSV</button>
          </a>
        )}
        <p><strong>Competitors ({competitorSignups.length})</strong></p>
        <ul>
          {competitorSignups.map((s) => (
            <li key={s.id}>
              {s.isTeam && s.teamName ? (
                <>Team "{s.teamName}" ({s.teamMembers.join(', ') || '—'}){s.chapter ? ` — ${s.chapter}` : ''} — {s.timeSlot?.room ?? 'no slot'}</>
              ) : (
                <>{s.user.name}{s.chapter ? ` — ${s.chapter}` : ''} — {s.timeSlot?.room ?? 'no slot'}</>
              )}
            </li>
          ))}
        </ul>
        <p><strong>Judges ({judgeSignups.length})</strong></p>
        <ul>
          {judgeSignups.map((s) => (
            <li key={s.id}>
              {s.user.name}
              {s.approved === false && <span className="badge">Pending authorization</span>}
              {user?.role === 'ADMIN' && (
                <>
                  <button className="no-print" onClick={() => apiPost('/signups/' + s.id + '/approve').then(load)}>Authorize</button>
                  <button className="no-print" onClick={() => apiPost('/signups/' + s.id + '/reject').then(load)}>Reject</button>
                </>
              )}
            </li>
          ))}
        </ul>
      </div>

      {assignments.length > 0 && (
        <AssignmentsPanel eventId={event.id} assignments={assignments} slots={event.timeSlots} judges={approvedJudges} isAdmin={user?.role === 'ADMIN'} onUpdated={(msg) => { setNotice(msg); load(); }} />
      )}

      {user?.role === 'ADMIN' && (
        <AdminScoresPanel eventId={event.id} onRecompute={computeResults} busy={busy} />
      )}

      {user?.role === 'ADMIN' && (
        <div className="card no-print">
          <h3>Admin — automation</h3>
          <div className="muted-btn-row">
            <button disabled={busy || event.status !== 'OPEN'} onClick={closeSignups}>Close signups</button>
            <button disabled={busy || event.status === 'OPEN'} onClick={runAssignment}>Run auto-assignment</button>
            <button disabled={busy || event.status === 'OPEN'} onClick={computeResults}>Compute results</button>
            <Link to={`/results/${event.id}`}><button className="secondary">View results</button></Link>
          </div>
          <div className="muted-btn-row" style={{ marginTop: 12 }}>
            <button className="secondary" disabled={busy} onClick={deleteEvent}>Delete event</button>
          </div>
        </div>
      )}

      {user && (
        <p className="subtle">
          {user.role === 'JUDGE' && <Link to="/judge">Go to scoring →</Link>}
          {user.role === 'ADMIN' && <Link to={`/results/${event.id}`}>View results →</Link>}
        </p>
      )}
    </div>
  );
}
