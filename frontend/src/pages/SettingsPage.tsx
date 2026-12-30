import { FormEvent, useEffect, useState } from 'react';
import { api, ApiError, fmtNumber } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Badge, Card, ErrorBanner, KeyValue, Notice, PageHeader, Spinner } from '../components/ui';

export default function SettingsPage() {
  const { refresh } = useAuth();
  const [data, setData] = useState<any | null>(null);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [pwMsg, setPwMsg] = useState<string | null>(null);
  const [pwErr, setPwErr] = useState<string | null>(null);

  async function load() {
    try {
      const res = await api('/settings');
      setData(res);
      setName(res.user?.name || '');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load settings');
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function saveProfile(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      await api('/settings', { method: 'PATCH', body: { name } });
      await refresh();
      await load();
      setMsg('Profile updated.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not update profile');
    }
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault();
    setPwErr(null);
    setPwMsg(null);
    try {
      await api('/settings/password', { method: 'POST', body: { current_password: currentPassword, new_password: newPassword } });
      setCurrentPassword('');
      setNewPassword('');
      setPwMsg('Password changed.');
    } catch (err) {
      setPwErr(err instanceof ApiError ? err.message : 'Could not change password');
    }
  }

  if (!data && !error) {
    return (
      <div className="page page-narrow">
        <PageHeader title="Settings" />
        <Spinner label="Loading settings…" />
      </div>
    );
  }
  const sys = data?.system || {};
  const research = sys.research || {};

  return (
    <div className="page page-narrow">
      <PageHeader title="Settings" subtitle="Account, security and system configuration overview." />
      <div className="stack">
        <Card title="Profile">
          <ErrorBanner message={error} />
          {msg && <Notice tone="good">{msg}</Notice>}
          <form className="form" onSubmit={saveProfile}>
            <label className="field">
              <span>Email</span>
              <input value={data?.user?.email || ''} disabled />
            </label>
            <label className="field">
              <span>Display name</span>
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required />
            </label>
            <div>
              <button className="btn btn-primary" type="submit">
                Save profile
              </button>
            </div>
          </form>
        </Card>

        <Card title="Change password">
          <ErrorBanner message={pwErr} />
          {pwMsg && <Notice tone="good">{pwMsg}</Notice>}
          <form className="form" onSubmit={changePassword}>
            <label className="field">
              <span>Current password</span>
              <input type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required autoComplete="current-password" />
            </label>
            <label className="field">
              <span>New password</span>
              <input type="password" minLength={8} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required autoComplete="new-password" />
            </label>
            <div>
              <button className="btn btn-primary" type="submit">
                Change password
              </button>
            </div>
          </form>
        </Card>

        <Card title="System status">
          <div className="badge-row">
            <Badge tone={sys.mock_mode ? 'warn' : 'good'}>{sys.mock_mode ? 'Mock mode ON' : 'Live mode'}</Badge>
            <Badge tone={sys.free_only_mode ? 'good' : 'bad'}>{sys.free_only_mode ? 'Free-only mode ON' : 'Free-only mode OFF'}</Badge>
          </div>
          <div className="kv-grid">
            <KeyValue label="Role">{data?.user?.role === 'admin' ? 'Administrator' : 'Member'}</KeyValue>
            <KeyValue label="Max architect revisions">{sys.max_revisions}</KeyValue>
            <KeyValue label="Max follow-up rounds">{sys.max_followup_rounds}</KeyValue>
            <KeyValue label="User API rate limit">{sys.user_rate_limit_per_min} requests / minute</KeyValue>
            <KeyValue label="Auth rate limit">{sys.auth_rate_limit_per_min} requests / minute</KeyValue>
            <KeyValue label="Max request size">{fmtNumber(sys.max_request_bytes)} bytes</KeyValue>
            <KeyValue label="LLM timeout">{sys.llm_timeout_seconds} seconds</KeyValue>
          </div>
        </Card>

        <Card title="Web research (Eyes)">
          <div className="env-grid">
            <div className="env-key">
              <code>TAVILY_API_KEY</code>
              <Badge tone={research.tavily_configured ? 'good' : 'muted'}>{research.tavily_configured ? 'Configured' : 'Not set'}</Badge>
              <span className="muted small">Primary search &amp; extraction</span>
            </div>
            <div className="env-key">
              <code>EXA_API_KEY</code>
              <Badge tone={research.exa_configured ? 'good' : 'muted'}>{research.exa_configured ? 'Configured' : 'Not set'}</Badge>
              <span className="muted small">Optional secondary search</span>
            </div>
            <div className="env-key">
              <code>JINA_API_KEY</code>
              <Badge tone={research.jina_configured ? 'good' : 'muted'}>{research.jina_configured ? 'Configured' : 'Not set'}</Badge>
              <span className="muted small">Optional Reader extraction (keyless mode available)</span>
            </div>
            <div className="env-key">
              <code>FIRECRAWL_API_KEY</code>
              <Badge tone={research.firecrawl_configured ? 'good' : 'muted'}>{research.firecrawl_configured ? 'Configured' : 'Not set'}</Badge>
              <span className="muted small">Optional multi-page crawling</span>
            </div>
          </div>
          <p className="muted small">
            {sys.mock_mode
              ? 'Mock mode is on: research uses clearly labelled mock sources.'
              : research.tavily_configured || research.exa_configured
                ? 'Live research is enabled. Extracted page content is treated as untrusted data and wrapped against prompt injection.'
                : 'No live search key is configured. ' +
                  (sys.mock_research_when_no_key ? 'Research falls back to clearly labelled mock sources.' : 'Research will report that no search provider is available.')}
          </p>
        </Card>

        <Card title="About NOVARYX">
          <p>
            NOVARYX is a multi-agent blueprint architect: one central conversational orchestrator plus Research, Blueprint Architect and Critique &amp; Validation agents. It produces research-backed blueprints, architecture diagrams,
            API/database designs, task sheets and validation reports. It is <strong>not</strong> a coding agent and does not generate application code, build apps or deploy software.
          </p>
        </Card>
      </div>
    </div>
  );
}
