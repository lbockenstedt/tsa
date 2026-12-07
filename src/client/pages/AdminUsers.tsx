import { useEffect, useState } from 'react';
import { apiGet, apiPost, apiPatch } from '../api.js';
import { useAuth } from '../auth/AuthContext.js';

interface AdminUser {
  id: number;
  email: string;
  name: string;
  role: 'ADMIN' | 'JUDGE' | 'COMPETITOR' | 'CHECKIN';
  judgeRequested: boolean;
  chapter: string | null;
  createdAt: string;
}

const ROLE_OPTIONS: AdminUser['role'][] = ['ADMIN', 'JUDGE', 'COMPETITOR', 'CHECKIN'];

export function AdminUsers() {
  const { user } = useAuth();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  useEffect(() => {
    loadUsers();
  }, []);

  async function loadUsers() {
    try {
      setLoading(true);
      setError('');
      const data = await apiGet<AdminUser[]>('/admin/users');
      setUsers(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load users');
    } finally {
      setLoading(false);
    }
  }

  async function approveJudge(id: number) {
    try {
      await apiPost(`/admin/users/${id}/approve-judge`);
      setStatus(`Approved judge request.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Approval failed');
    }
  }

  async function rejectJudge(id: number) {
    try {
      await apiPost(`/admin/users/${id}/reject-judge`);
      setStatus(`Rejected judge request.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rejection failed');
    }
  }

  async function changeRole(id: number, newRole: AdminUser['role']) {
    try {
      await apiPatch(`/admin/users/${id}/role`, { role: newRole });
      setStatus(`Role updated.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Role update failed');
    }
  }

  const pending = users.filter((u) => u.judgeRequested);

  if (loading) return <p>Loading users…</p>;

  return (
    <div className="col" style={{ gap: '1.5rem' }}>
      <h2>Admin – User Management</h2>

      {error && <p className="error">{error}</p>}
      {status && <p className="subtle">{status}</p>}

      {/* Pending Judge Approvals */}
      <div className="card">
        <h3>Pending Judge Approvals</h3>
        {pending.length === 0 ? (
          <p>No pending judge approval requests.</p>
        ) : (
          <ul style={{ listStyle: 'none', padding: 0 }}>
            {pending.map((u) => (
              <li key={u.id} className="row" style={{ justifyContent: 'space-between' }}>
                <div>
                  <strong>{u.name}</strong> · {u.email}
                  {u.chapter && <span className="subtle"> ({u.chapter})</span>}
                </div>
                <div className="row" style={{ gap: '0.5rem' }}>
                  <button onClick={() => approveJudge(u.id)}>Approve as Judge</button>
                  <button onClick={() => rejectJudge(u.id)}>Reject</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* All Users */}
      <div className="card">
        <h3>All Users</h3>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Chapter</th>
              <th>Role</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.name}</td>
                <td>{u.email}</td>
                <td>{u.chapter ?? '—'}</td>
                <td>
                  <select
                    value={u.role}
                    disabled={user?.id === u.id || user?.sub === u.id}
                    onChange={(e) => changeRole(u.id, e.target.value as AdminUser['role'])}
                  >
                    {ROLE_OPTIONS.map((r) => (
                      <option key={r} value={r}>{r}</option>
                    ))}
                  </select>
                </td>
                <td>
                  {u.judgeRequested && <span className="badge">Pending judge</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
