import { useEffect, useState } from 'react';
import { api, ApiError, fmtDate, fmtNumber } from '../lib/api';
import { Badge, Card, ErrorBanner, Notice, PageHeader, Spinner } from '../components/ui';

const GROUPS = ['orchestrator', 'research', 'architect', 'critique'];
const QUOTA_FIELDS: { key: string; label: string }[] = [
  { key: 'rpm', label: 'Requests / minute' },
  { key: 'rpd', label: 'Requests / day' },
  { key: 'tpm', label: 'Tokens / minute' },
  { key: 'tpd', label: 'Tokens / day' },
  { key: 'concurrency_limit', label: 'Concurrency' },
  { key: 'input_cost_per_million', label: 'Input cost / 1M' },
  { key: 'output_cost_per_million', label: 'Output cost / 1M' },
  { key: 'monthly_credit_limit', label: 'Monthly credit limit' },
];

const HEALTH_TONE: Record<string, 'good' | 'warn' | 'bad' | 'muted'> = { ok: 'good', cooldown: 'warn', degraded: 'warn', invalid_key: 'bad', disabled: 'muted' };

const USAGE_TONE: Record<string, 'good' | 'warn' | 'bad' | 'muted' | 'info'> = {
  success: 'good',
  reserved: 'info',
  failed: 'bad',
  rate_limited: 'warn',
  rejected: 'muted',
  invalid_key: 'bad',
  malformed: 'warn',
};

function ProviderCard({ snap, onUpdate }: { snap: any; onUpdate: (snap: any) => void }) {
  const cfg = snap.config;
  const usage = snap.usage || {};
  const remaining = snap.remaining || {};
  const [form, setForm] = useState<any>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    const f: any = {
      display_name: cfg.display_name || '',
      model: cfg.model || '',
      priority: cfg.priority ?? 50,
      enabled: !!cfg.enabled,
      paid: !!cfg.paid,
      model_groups: cfg.model_groups || [],
      rpm: cfg.rpm ?? '',
      rpd: cfg.rpd ?? '',
      tpm: cfg.tpm ?? '',
      tpd: cfg.tpd ?? '',
      concurrency_limit: cfg.concurrency_limit ?? '',
      input_cost_per_million: cfg.input_cost_per_million ?? '',
      output_cost_per_million: cfg.output_cost_per_million ?? '',
      monthly_credit_limit: cfg.monthly_credit_limit ?? '',
    };
    setForm(f);
  }, [cfg]);

  function toggleGroup(g: string) {
    const groups: string[] = form.model_groups || [];
    setForm({ ...form, model_groups: groups.includes(g) ? groups.filter((x) => x !== g) : [...groups, g] });
  }

  async function save() {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const body: any = {
        display_name: form.display_name,
        model: String(form.model).trim(),
        priority: Number(form.priority) || 0,
        enabled: !!form.enabled,
        paid: !!form.paid,
        model_groups: form.model_groups,
      };
      const unknown_fields: string[] = [];
      for (const f of QUOTA_FIELDS) {
        const raw = String(form[f.key] ?? '').trim();
        if (raw === '') unknown_fields.push(f.key);
        else body[f.key] = Number(raw);
      }
      body.unknown_fields = unknown_fields;
      const res = await api(`/admin/providers/${cfg.id}`, { method: 'PATCH', body });
      if (res.provider) onUpdate(res.provider);
      setMsg('Saved. New routing and quota values apply to the next request.');
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : 'Could not save provider');
    } finally {
      setBusy(false);
    }
  }

  async function resetHealth() {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await api(`/admin/providers/${cfg.id}/reset-health`, { method: 'POST' });
      if (res.provider) onUpdate(res.provider);
      setMsg('Health reset. Cooldown cleared and invalid-key lock removed. Test with a real request before relying on it.');
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : 'Could not reset health');
    } finally {
      setBusy(false);
    }
  }

  async function validate() {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await api(`/admin/providers/${cfg.id}/validate`, { method: 'POST' });
      setMsg(res.configured ? `Environment keys present. ${res.note}` : `Missing environment variables: ${res.missing_env.join(', ')}. ${res.note}`);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : 'Validation failed');
    } finally {
      setBusy(false);
    }
  }

  const isMock = cfg.provider === 'mock';
  const quotaSummary = (label: string, limit: any, used: any, rem: any) => (
    <div className="quota-cell">
      <div className="quota-label">{label}</div>
      <div className="quota-values">
        {fmtNumber(used)} used{limit !== null && limit !== undefined ? ` / ${fmtNumber(limit)}` : ' / limit unknown'}
      </div>
      {limit !== null && limit !== undefined && <div className="muted small">remaining {fmtNumber(rem)}</div>}
      {limit !== null && limit !== undefined && <div className="mini-bar"><div style={{ width: `${Math.min(100, limit > 0 ? (used / limit) * 100 : 0)}%` }} /></div>}
    </div>
  );

  return (
    <article className="provider-card">
      <div className="provider-head">
        <div>
          <div className="provider-name">
            {cfg.display_name || `${cfg.provider}/${cfg.model}`} {isMock && <Badge tone="warn">mock</Badge>}
          </div>
          <div className="muted small">
            {cfg.provider} / <code>{cfg.model}</code>
          </div>
        </div>
        <div className="badge-row">
          {snap.effective_paid ? <Badge tone="bad">Paid</Badge> : <Badge tone="good">Free</Badge>}
          <Badge tone={HEALTH_TONE[cfg.health_status] || 'muted'}>{cfg.health_status}</Badge>
          {snap.in_cooldown && <Badge tone="warn">cooldown {snap.cooldown_remaining_seconds}s</Badge>}
          {!cfg.enabled && <Badge tone="muted">disabled</Badge>}
        </div>
      </div>
      <div className="quota-grid">
        {quotaSummary('RPM', cfg.rpm, usage.rpm_used, remaining.rpm)}
        {quotaSummary('RPD', cfg.rpd, usage.rpd_used, remaining.rpd)}
        {quotaSummary('TPM', cfg.tpm, usage.tpm_used, remaining.tpm)}
        {quotaSummary('TPD', cfg.tpd, usage.tpd_used, remaining.tpd)}
        {quotaSummary('Concurrency', cfg.concurrency_limit, usage.concurrent, remaining.concurrency)}
      </div>
      {cfg.last_error && (
        <div className="provider-error small">
          <strong>Last error:</strong> {cfg.last_error} {cfg.last_error_at ? <span className="muted">({fmtDate(cfg.last_error_at)})</span> : null}
        </div>
      )}
      <div className="provider-meta small muted">
        Groups: {(cfg.model_groups || []).join(', ') || 'none'} · Last success: {fmtDate(cfg.last_success_at)} · Today tokens: {fmtNumber(usage.day_success_tokens)}
      </div>
      <ErrorBanner message={err} />
      {msg && <Notice tone="info">{msg}</Notice>}
      <div className="provider-actions">
        <button className="btn btn-sm" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Close editor' : 'Edit quotas & routing'}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={validate} disabled={busy}>
          Check configuration
        </button>
        {(cfg.health_status !== 'ok' || snap.in_cooldown) && (
          <button className="btn btn-sm" onClick={resetHealth} disabled={busy}>
            Reset health
          </button>
        )}
      </div>
      {expanded && (
        <div className="provider-editor">
          <div className="form-row">
            <label className="field">
              <span>Display name</span>
              <input value={form.display_name || ''} onChange={(e) => setForm({ ...form, display_name: e.target.value })} maxLength={120} />
            </label>
            <label className="field">
              <span>Model ID</span>
              <input value={form.model || ''} onChange={(e) => setForm({ ...form, model: e.target.value })} maxLength={160} disabled={isMock} />
            </label>
            <label className="field field-sm">
              <span>Default priority</span>
              <input type="number" min={0} max={1000} value={form.priority ?? 50} onChange={(e) => setForm({ ...form, priority: e.target.value })} />
            </label>
          </div>
          <div className="field">
            <span>Model groups</span>
            <div className="check-row">
              {GROUPS.map((g) => (
                <label key={g} className="check">
                  <input type="checkbox" checked={(form.model_groups || []).includes(g)} onChange={() => toggleGroup(g)} /> {g}
                </label>
              ))}
            </div>
          </div>
          <div className="check-row">
            <label className="check">
              <input type="checkbox" checked={!!form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} /> Enabled
            </label>
            <label className="check">
              <input type="checkbox" checked={!!form.paid} disabled={isMock} onChange={(e) => setForm({ ...form, paid: e.target.checked })} /> Paid model (blocked in free-only mode)
            </label>
          </div>
          <div className="quota-form-grid">
            {QUOTA_FIELDS.map((f) => (
              <label key={f.key} className="field">
                <span>{f.label}</span>
                <input
                  type="number"
                  min={0}
                  step={f.key.includes('cost') || f.key === 'monthly_credit_limit' ? '0.001' : '1'}
                  value={form[f.key] ?? ''}
                  onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                  placeholder="unknown"
                />
              </label>
            ))}
          </div>
          <p className="muted small">Leave a field empty to mark that limit as <strong>unknown</strong>. Unknown limits are never enforced and never guessed. Enter 0 to block that dimension completely.</p>
          <button className="btn btn-primary btn-sm" onClick={save} disabled={busy}>
            {busy ? 'Saving…' : 'Save provider configuration'}
          </button>
        </div>
      )}
    </article>
  );
}

export default function ApiControlPage() {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const res = await api('/admin/overview');
      setData(res);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load API control centre');
    }
  }

  useEffect(() => {
    load();
  }, []);

  if (!data) {
    return (
      <div className="page">
        <PageHeader title="API Control Centre" />
        {error ? <ErrorBanner message={error} /> : <Spinner label="Loading providers and usage…" />}
      </div>
    );
  }

  const system = data.system || {};
  const providers: any[] = data.providers || [];
  const routing = data.routing || {};

  return (
    <div className="page">
      <PageHeader
        title="API Control Centre"
        subtitle="Provider routing, health, quotas and observed usage. Quota values are admin-editable and apply immediately. Secrets are read only from environment variables and are never shown here."
        actions={
          <button className="btn" onClick={load}>
            Refresh
          </button>
        }
      />
      <ErrorBanner message={error} />
      <div className="mode-row">
        <Badge tone={system.mock_mode ? 'warn' : 'good'}>{system.mock_mode ? 'Mock mode ON — no live LLM calls' : 'Live mode — real providers in use'}</Badge>
        <Badge tone={system.free_only_mode ? 'good' : 'bad'}>{system.free_only_mode ? 'Free-only mode ON — paid models blocked' : 'Free-only mode OFF'}</Badge>
        <span className="muted small">
          Max revisions: {system.max_revisions} · User rate limit: {system.user_rate_limit_per_min}/min · Auth limit: {system.auth_rate_limit_per_min}/min
        </span>
      </div>

      <Card title="Environment keys (presence only)">
        <div className="env-grid">
          {(data.env_keys || []).map((k: any) => (
            <div key={k.name} className="env-key">
              <code>{k.name}</code>
              <Badge tone={k.configured ? 'good' : 'muted'}>{k.configured ? 'Configured' : 'Not set'}</Badge>
              <span className="muted small">{k.group}</span>
            </div>
          ))}
        </div>
        <p className="muted small">Key values are never sent to the browser, stored in the database or written to logs. Set them in the local <code>.env</code> file or environment, then restart the server.</p>
      </Card>

      <Card title="Routing preview (ordered fallback chains)">
        <div className="routing-grid">
          {GROUPS.map((g) => (
            <div key={g} className="routing-col">
              <h3>{g}</h3>
              <ol className="routing-list">
                {(routing[g] || []).map((c: any) => (
                  <li key={c.id} className={c.selectable ? '' : 'inactive'}>
                    <div className="routing-item">
                      <div>
                        <strong>{c.provider}</strong> <span className="muted small">{c.model}</span>
                        <div className="badge-row">
                          <Badge tone="neutral">priority {c.priority}</Badge>
                          {c.selectable ? <Badge tone="good">active</Badge> : null}
                          {(c.missing_env || []).length > 0 && <Badge tone="warn">missing key</Badge>}
                          {c.paid_blocked_in_free_only && <Badge tone="bad">paid blocked</Badge>}
                          {c.mock_disabled && <Badge tone="muted">mock off</Badge>}
                          {!c.enabled && <Badge tone="muted">disabled</Badge>}
                          {c.health_status !== 'ok' && <Badge tone="warn">{c.health_status}</Badge>}
                        </div>
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </div>
        <p className="muted small">The router tries providers in this order and visits each one at most once per call. A 429 puts a provider into cooldown and moves on; an invalid key disables the provider until an admin resets it. Mock is only used when mock mode is on.</p>
      </Card>

      <h2 className="section-title">Providers ({providers.length})</h2>
      {system.mock_mode && <Notice tone="warn">Mock mode is ON. Real API keys may be present, but live providers are not called while <code>LLM_MOCK_MODE=true</code>.</Notice>}
      <div className="stack">
        {providers.map((snap) => (
          <ProviderCard
            key={snap.config.id}
            snap={snap}
            onUpdate={(updated) => setData((prev: any) => ({ ...prev, providers: prev.providers.map((p: any) => (p.config.id === updated.config.id ? updated : p)) }))}
          />
        ))}
      </div>

      <Card title="Recent API usage records" actions={<button className="btn btn-sm" onClick={load}>Refresh</button>}>
        <div className="table-wrap">
          <table className="table table-sm">
            <thead>
              <tr>
                <th>Time</th>
                <th>Group / agent</th>
                <th>Provider / model</th>
                <th>Status</th>
                <th>Tokens (est. → actual in/out)</th>
                <th>Latency</th>
                <th>Error</th>
              </tr>
            </thead>
            <tbody>
              {(data.recent_usage || []).map((u: any) => (
                <tr key={u.id}>
                  <td>{fmtDate(u.created_at)}</td>
                  <td>
                    {u.model_group} <span className="muted">/ {u.agent}</span>
                  </td>
                  <td>
                    {u.provider} <span className="muted">/ {u.model}</span>
                  </td>
                  <td>
                    <Badge tone={USAGE_TONE[u.status] || 'neutral'}>{u.status}</Badge>
                  </td>
                  <td>
                    {fmtNumber(u.reserved_tokens)} → {fmtNumber(u.actual_input_tokens)} / {fmtNumber(u.actual_output_tokens)}
                  </td>
                  <td>{u.latency_ms !== null && u.latency_ms !== undefined ? `${u.latency_ms} ms` : '—'}</td>
                  <td>{u.error_type || '—'}</td>
                </tr>
              ))}
              {(data.recent_usage || []).length === 0 && (
                <tr>
                  <td colSpan={7} className="muted">
                    No API usage recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
