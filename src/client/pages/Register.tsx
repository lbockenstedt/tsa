import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext.js';

export function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [chapter, setChapter] = useState('');
  const [intent, setIntent] = useState<'COMPETITOR' | 'JUDGE'>('COMPETITOR');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await register(email, password, name, intent === 'JUDGE', chapter || undefined);
      navigate('/events');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Registration failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ maxWidth: 380, margin: '2rem auto' }}>
      <h2>Register</h2>
      <form className="col" onSubmit={submit}>
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} /></label>
        <label>School / Chapter<input value={chapter} onChange={(e) => setChapter(e.target.value)} placeholder="e.g. Westside High TSA" /></label>
        <label>
          I want to…
          <select value={intent} onChange={(e) => setIntent(e.target.value as 'COMPETITOR' | 'JUDGE')}>
            <option value="COMPETITOR">Compete (individual or team captain)</option>
            <option value="JUDGE">Volunteer to Judge (requires admin approval)</option>
          </select>
        </label>
        {intent === 'JUDGE' && (
          <p className="subtle">Judge accounts require approval from an administrator before you can sign up to judge or enter scores.</p>
        )}
        {error && <p className="error">{error}</p>}
        <button disabled={busy}>{busy ? 'Creating…' : 'Create account'}</button>
      </form>
      <p className="subtle">Already have an account? <Link to="/login">Log in</Link></p>
    </div>
  );
}
