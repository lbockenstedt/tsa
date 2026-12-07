import { useEffect, useState } from 'react';
import { apiGet, apiPatch } from '../api.js';

export interface EventSlot {
  id: number;
  startsAt: string;
  endsAt: string;
  capacity: number;
  room: string;
}

export interface JudgeOption {
  id: number;
  name: string;
}

export interface AssignmentItem {
  id: number;
  room: string;
  timeSlot: { id: number; startsAt: string; endsAt: string; room: string };
  competitor: { id: number; name: string };
  judge: { id: number; name: string };
  signup?: {
    isTeam: boolean;
    teamName: string | null;
    teamMembers: string[];
    chapter: string | null;
  } | null;
}

export function AssignmentsPanel({
  eventId,
  assignments,
  slots,
  judges,
  isAdmin,
  onUpdated,
}: {
  eventId: number;
  assignments: AssignmentItem[];
  slots: EventSlot[];
  judges: JudgeOption[];
  isAdmin: boolean;
  onUpdated: (msg: string) => void;
}) {
  if (assignments.length === 0) return null;

  const [drafts, setDrafts] = useState<Record<number, { timeSlotId: number; judgeUserId: number }>>({});

  const handleSave = async (assignmentId: number) => {
    const { timeSlotId, judgeUserId } = drafts[assignmentId];
    await apiPatch(`/assignments/${assignmentId}`, { timeSlotId, judgeUserId });
    onUpdated('Assignment updated.');
  };

  return (
    <div className="card">
      <h2>Assignments Schedule</h2>
      <div className="row no-print">
        <button type="button" onClick={() => window.print()}>Print</button>
        {isAdmin && (
          <a href={`/api/assignments/event/${eventId}/export.csv`} download>
            <button type="button" className="secondary">
              Export Schedule CSV
            </button>
          </a>
        )}
      </div>
      <table>
        <thead>
          <tr>
            <th>Time Slot</th>
            <th>Room</th>
            <th>Competitor / Team</th>
            <th>Chapter</th>
            <th>Judge</th>
            {isAdmin && <th>Action</th>}
          </tr>
        </thead>
        <tbody>
          {assignments.map((a) => (
            <tr key={a.id}>
              <td>{a.timeSlot.startsAt} - {a.timeSlot.endsAt}</td>
              <td>{a.timeSlot.room}</td>
              <td>{a.signup?.teamName || a.competitor.name}</td>
              <td>{a.signup?.chapter}</td>
              <td>
                {isAdmin ? (
                  <select
                    value={drafts[a.id]?.judgeUserId || a.judge.id}
                    onChange={(e) =>
                      setDrafts({
                        ...drafts,
                        [a.id]: { ...drafts[a.id], judgeUserId: parseInt(e.target.value) },
                      })
                    }
                  >
                    {judges.map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  a.judge.name
                )}
              </td>
              {isAdmin && (
                <td>
                  <select
                    value={drafts[a.id]?.timeSlotId || a.timeSlot.id}
                    onChange={(e) =>
                      setDrafts({
                        ...drafts,
                        [a.id]: { ...drafts[a.id], timeSlotId: parseInt(e.target.value) },
                      })
                    }
                  >
                    {slots.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.startsAt} - {s.endsAt} ({s.room})
                      </option>
                    ))}
                  </select>
                  <button type="button" onClick={() => handleSave(a.id)}>
                    Save
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AdminScoresPanel({
  eventId,
  onRecompute,
  busy,
}: {
  eventId: number;
  onRecompute: () => void;
  busy: boolean;
}) {
  const [scores, setScores] = useState<
    {
      id: number;
      criteriaName: string;
      score: number;
      judge: { id: number; name: string };
      assignment: { id: number; room: string; competitor: { id: number; name: string } };
      signup?: { isTeam: boolean; teamName: string | null; chapter: string | null } | null;
    }[]
  >([]);
  const [rubric, setRubric] = useState<{ name: string; maxScore: number }[]>([]);
  const [message, setMessage] = useState('');

  useEffect(() => {
    const fetchScores = async () => {
      try {
        const data = await apiGet<{ rubric: { name: string; maxScore: number }[]; scores: typeof scores }>(
          `/scores/event/${eventId}`
        );
        setScores(data.scores);
        setRubric(data.rubric);
      } catch {
        // silent error handling
      }
    };

    fetchScores();
  }, [eventId]);

  if (scores.length === 0) return null;

  const handleScoreChange = async (scoreId: number, newScore: number) => {
    await apiPatch(`/scores/${scoreId}`, { score: newScore });
    setMessage('Score updated.');
  };

  return (
    <div className="card no-print">
      <h2>Admin — Submitted Scores (Edit & Recompute)</h2>
      <table>
        <thead>
          <tr>
            <th>Competitor/Team</th>
            <th>Judge</th>
            <th>Criterion</th>
            <th>Score</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {scores.map((row) => (
            <tr key={row.id}>
              <td>{row.signup?.teamName || row.assignment.competitor.name}</td>
              <td>{row.judge.name}</td>
              <td>{row.criteriaName}</td>
              <td>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={rubric.find((r) => r.name === row.criteriaName)?.maxScore || 100}
                  value={row.score}
                  onChange={(e) => handleScoreChange(row.id, parseFloat(e.target.value))}
                />
              </td>
              <td>
                <button type="button" onClick={() => handleScoreChange(row.id, row.score)}>
                  Update
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div>
        <button onClick={onRecompute} disabled={busy}>
          Recompute results
        </button>
        {message && <p>{message}</p>}
      </div>
    </div>
  );
}
