import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, fmtDate, fmtNumber } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Badge, Card, EmptyState, ErrorBanner, Notice, PageHeader, Spinner } from '../components/ui';

type ProviderConnection = {
  provider: string;
  connected: boolean;
  status: string;
  mask: string;
  account_id: string | null;
  model: string | null;
  last_error: string | null;
  last_tested_at: string | null;
  updated_at: string | null;
};

type ProviderInfo = {
  id: string;
  name: string;
  group: 'AI' | 'Research';
  description: string;
  requires_account_id: boolean;
  models: string[];
  adapter: string;
  connection: ProviderConnection | null;
};

function StatusBadge({ status }: { status: string }) {
  if (status === 'testing') return <Badge tone="warn">Testing connection</Badge>;
  if (status === 'connected') return <Badge tone="good">Connected</Badge>;
  if (status === 'failed') return <Badge tone="bad">Connection failed</Badge>;
  return <Badge tone="muted">Not connected</Badge>;
}

function ProviderCard({ provider, onChanged }: { provider: ProviderInfo; onChanged: () => Promise<void> }) {
  const conn = provider.connection;
  const [apiKey, setApiKey] = useState('');
  const [accountId, setAccountId] = useState('');
  const [model, setModel] = useState('');
  const [busy, setBusy] = useState<'test' | 'save' | 'disconnect' | null>(null);
  const [statusOverride, setStatusOverride] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [messageTone, setMessageTone] = useState<'good' | 'bad'>('good');

  useEffect(() => {
    setApiKey('');
    setAccountId(conn?.account_id || '');
    setModel(conn?.model || provider.models[0] || '');
    setStatusOverride(null);
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider.id, conn?.updated_at, conn?.status, conn?.model, conn?.account_id]);

  const status = busy === 'test' ? 'testing' : statusOverride || (conn ? (conn.status === 'failed' ? 'failed' : 'connected') : 'not_connected');
  const modelOptions = provider.models.includes(model) || !model ? provider.models : [model, ...provider.models];

  async function runTest() {
    setError(null);
    setMessage(null);
    if (!apiKey.trim() && !conn) {
      setError('Enter an API key first.');
      setStatusOverride('failed');
      return;
    }
    setBusy('test');
    try {
      const body: any = {};
      if (apiKey.trim()) body.api_key = apiKey.trim();
      if (provider.requires_account_id && accountId.trim()) body.account_id = accountId.trim();
      if (model) body.model = model;
      const res = await api(`/credentials/providers/${provider.id}/test`, { method: 'POST', body });
      setMessage(res.message || (res.ok ? 'Connection successful.' : 'Connection failed.'));
      setMessageTone(res.ok ? 'good' : 'bad');
      setStatusOverride(res.ok ? (conn ? 'connected' : 'not_connected') : 'failed');
      if (res.ok && conn) await onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not test the connection');
      setStatusOverride('failed');
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    setError(null);
    setMessage(null);
    if (!apiKey.trim() && !conn) {
      setError('Enter an API key first.');
      return;
    }
    setBusy('save');
    try {
      const body: any = {};
      if (apiKey.trim()) body.api_key = apiKey.trim();
      if (accountId.trim()) body.account_id = accountId.trim();
      if (model) body.model = model;
      const res = await api(`/credentials/providers/${provider.id}`, { method: 'PUT', body });
      setApiKey('');
      setMessage(res.message || 'Connection saved.');
      setMessageTone('good');
      setStatusOverride(null);
      await onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not save the connection');
    } finally {
      setBusy(null);
    }
  }

  async function disconnect() {
    setError(null);
    setMessage(null);
    setBusy('disconnect');
    try {
      await api(`/credentials/providers/${provider.id}`, { method: 'DELETE' });
      setApiKey('');
      setAccountId('');
      setMessage('Connection removed.');
      setMessageTone('good');
      setStatusOverride(null);
      await onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not disconnect');
    } finally {
      setBusy(null);
    }
  }

  return (
    <article className="provider-card">
      <div className="provider-head">
        <div>
          <div className="provider-name">{provider.name}</div>
          <div className="muted small">{provider.description}</div>
        </div>
        <div className="badge-row">
          <StatusBadge status={status} />
        </div>
      </div>
      <div className="provider-meta small muted">
        Adapter: {provider.adapter}
        {conn?.mask ? (
          <>
            {' '}
            · Saved key: <code>{conn.mask}</code>
          </>
        ) : null}
        {conn?.last_tested_at ? <> · Last test: {fmtDate(conn.last_tested_at)}</> : null}
      </div>
      {conn?.last_error && status === 'failed' && (
        <div className="provider-error small">
          <strong>Last error:</strong> {conn.last_error}
        </div>
      )}
      <div className="provider-editor">
        <div className="form-row">
          <label className="field">
            <span>API key</span>
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={conn?.mask ? `Saved: ${conn.mask} (type a new key to replace it)` : `Enter API key`}
              maxLength={4000}
            />
          </label>
          {provider.requires_account_id && (
            <label className="field">
              <span>Account ID</span>
              <input value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder="Cloudflare Account ID" maxLength={200} />
            </label>
          )}
          {provider.models.length > 0 && (
            <label className="field">
              <span>Model</span>
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                {modelOptions.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <p className="muted small">The full key is never shown again after saving. Only the masked ending is displayed.</p>
        <ErrorBanner message={error} />
        {message && <Notice tone={messageTone}>{message}</Notice>}
        <div className="provider-actions">
          <button className="btn btn-sm" onClick={runTest} disabled={busy !== null}>
            {busy === 'test' ? 'Testing connection…' : 'Test Connection'}
          </button>
          <button className="btn btn-primary btn-sm" onClick={save} disabled={busy !== null}>
            {busy === 'save' ? 'Saving…' : conn ? 'Save Connection' : 'Save Connection'}
          </button>
          <button className="btn btn-danger-ghost btn-sm" onClick={disconnect} disabled={busy !== null || !conn}>
            Disconnect
          </button>
        </div>
      </div>
    </article>
  );
}

export default function ApiIntegrationsPage() {
  const { signedIn, loading } = useAuth();
  const [data, setData] = useState<any | null>(null);
  const [usage, setUsage] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    try {
      const [providersRes, usageRes] = await Promise.all([api('/credentials/providers'), api('/credentials/usage')]);
      setData(providersRes);
      setUsage(usageRes.usage || []);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not load API integrations');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (signedIn) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signedIn]);

  if (loading) {
    return (
      <div className="page">
        <PageHeader title="API Integrations" />
        <Spinner label="Checking your session…" />
      </div>
    );
  }

  if (!signedIn) {
    return (
      <div className="page">
        <PageHeader title="API Integrations" subtitle="Connect your own provider API keys." />
        <Card title="Sign in required">
          <EmptyState title="Sign in to manage API integrations">
            <p>Personal API keys belong to an account. Sign in or create an account to connect providers and see your own usage.</p>
            <p>You can still create blueprints without an account. API Integrations is the only page that needs sign-in.</p>
            <div className="badge-row" style={{ marginTop: 12 }}>
              <Link to="/login" className="btn btn-primary btn-sm">
                Sign in
              </Link>
              <Link to="/login?mode=register" className="btn btn-ghost btn-sm">
                Create account
              </Link>
            </div>
          </EmptyState>
        </Card>
      </div>
    );
  }

  const providers: ProviderInfo[] = data?.providers || [];
  const aiProviders = providers.filter((p) => p.group === 'AI');
  const researchProviders = providers.filter((p) => p.group === 'Research');

  return (
    <div className="page">
      <PageHeader
        title="API Integrations"
        subtitle="Connect your own provider API keys. Your keys are encrypted on the server and only your account can use them. Without a personal key, NOVARYX uses its platform keys and normal fallback chain."
        actions={
          <button className="btn" onClick={load} disabled={busy}>
            {busy ? 'Refreshing…' : 'Refresh'}
          </button>
        }
      />
      <ErrorBanner message={error} />
      {data && !data.encryption_configured && (
        <Notice tone="warn">
          Credential encryption is not configured on the server. Set <code>CREDENTIAL_ENCRYPTION_KEY</code> before you save or test a personal key.
        </Notice>
      )}
      {!data && busy && <Spinner label="Loading providers…" />}

      {data && (
        <>
          <h2 className="section-title">AI providers ({aiProviders.length})</h2>
          <div className="stack">
            {aiProviders.map((p) => (
              <ProviderCard key={p.id} provider={p} onChanged={load} />
            ))}
          </div>

          <h2 className="section-title">Research providers ({researchProviders.length})</h2>
          <div className="stack">
            {researchProviders.map((p) => (
              <ProviderCard key={p.id} provider={p} onChanged={load} />
            ))}
          </div>
        </>
      )}

      <Card title="Personal usage" actions={<span className="muted small">Real recorded requests only. No quotas or credits are estimated.</span>}>
        {usage.length === 0 ? (
          <EmptyState title="No usage recorded yet">
            <p>
              Usage appears here after your account makes a real provider request. Each row shows whether the request used your personal key or a platform key.
            </p>
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table table-sm">
              <thead>
                <tr>
                  <th>Provider</th>
                  <th>Model</th>
                  <th>Key source</th>
                  <th>Requests</th>
                  <th>Tokens (in / out)</th>
                  <th>Last successful request</th>
                  <th>Connection status</th>
                </tr>
              </thead>
              <tbody>
                {usage.map((u: any, i: number) => (
                  <tr key={`${u.provider}-${u.model}-${u.key_source}-${i}`}>
                    <td>{u.provider}</td>
                    <td>{u.model || '—'}</td>
                    <td>
                      {u.key_source === 'personal' ? <Badge tone="info">Personal key</Badge> : <Badge tone="neutral">Platform key</Badge>}
                    </td>
                    <td>
                      {fmtNumber(u.request_count)} <span className="muted small">({fmtNumber(u.success_count)} ok)</span>
                    </td>
                    <td>
                      {fmtNumber(u.input_tokens)} / {fmtNumber(u.output_tokens)}
                    </td>
                    <td>{u.last_success_at ? fmtDate(u.last_success_at) : '—'}</td>
                    <td>
                      {u.connected ? (
                        <Badge tone={u.connection_status === 'failed' ? 'bad' : 'good'}>{u.connection_status === 'failed' ? 'Connection failed' : 'Connected'}</Badge>
                      ) : (
                        <Badge tone="muted">Not connected</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
