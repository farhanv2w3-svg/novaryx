import React from 'react';

export function Badge({ tone = 'neutral', children }: { tone?: 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'muted'; children: React.ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Progress({ value, label }: { value: number; label?: string }) {
  const clamped = Math.max(0, Math.min(100, value || 0));
  return (
    <div className="progress-wrap" aria-label={label || 'Progress'}>
      <div className="progress-track">
        <div className="progress-fill" style={{ width: `${clamped}%` }} />
      </div>
      {label !== '' && <span className="progress-label">{clamped}%</span>}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="spinner-wrap">
      <span className="spinner" /> <span className="muted">{label || 'Loading…'}</span>
    </div>
  );
}

const ERROR_GUIDANCE: Record<string, { title: string; guidance: string }> = {
  invalid_key: {
    title: 'Authentication failure',
    guidance: 'Check that the provider API key in .env is valid, active, and has not expired.',
  },
  missing_key: {
    title: 'Missing API key',
    guidance: 'Set the required environment variable in .env and restart the server (or enable LLM_MOCK_MODE=true).',
  },
  model_unavailable: {
    title: 'Invalid or unavailable model',
    guidance: 'Verify the model ID in API Control Centre is spelled correctly and supported by the provider.',
  },
  rate_limited: {
    title: 'Rate limit exceeded',
    guidance: 'Provider quota or rate limit was reached. Wait for cooldown or enable another fallback provider.',
  },
  provider_unavailable: {
    title: 'Provider unavailable',
    guidance: 'The upstream provider returned a server error (5xx). Retry shortly or rely on fallback providers.',
  },
  network_error: {
    title: 'Network connectivity failure',
    guidance: 'Could not reach the provider over the network. Check internet access, DNS, proxy, or firewall.',
  },
  ssl_error: {
    title: 'SSL certificate failure',
    guidance: 'TLS certificate verification failed. Check your OS trust store or antivirus/proxy root certificate.',
  },
  timeout: {
    title: 'Request timeout',
    guidance: 'The provider timed out before responding. Retry or increase LLM_TIMEOUT_SECONDS.',
  },
  token_limit: {
    title: 'Token or context limit exceeded',
    guidance: 'The prompt or output exceeded the model token limit. Shorten the input or use a larger-context model.',
  },
  unknown_error: {
    title: 'Unknown error',
    guidance: 'The provider returned an unclassified error. Review the diagnostic summary below.',
  },
};

export function ErrorBanner({ message, details }: { message: string | null | undefined; details?: any }) {
  if (!message) return null;
  const attempts: any[] = Array.isArray(details?.attempts) ? details.attempts : [];
  return (
    <div className="error-banner" role="alert">
      <div>{message}</div>
      {attempts.length > 0 && (
        <ul className="small" style={{ marginTop: '0.5rem', marginBottom: 0, paddingLeft: '1.25rem' }}>
          {attempts.map((a, idx) => {
            const info = ERROR_GUIDANCE[a.error_type] || ERROR_GUIDANCE.unknown_error;
            return (
              <li key={idx}>
                <strong>
                  {a.provider}/{a.model}
                </strong>{' '}
                — <strong>{info.title}</strong>
                {a.http_status ? ` (HTTP ${a.http_status})` : ''}: {a.detail}
                <div className="muted">{info.guidance}</div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warn' | 'good' | 'bad'; children: React.ReactNode }) {
  return <div className={`notice notice-${tone}`}>{children}</div>;
}

export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-title">{title}</div>
      {children && <div className="empty-body">{children}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className = '' }: { title?: string; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="page-sub">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

export function KeyValue({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="kv">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function StageBadge({ stage }: { stage: string }) {
  const map: Record<string, { label: string; tone: 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'muted' }> = {
    clarifying: { label: 'Needs answers', tone: 'warn' },
    ready: { label: 'Ready to generate', tone: 'info' },
    generating: { label: 'Generating…', tone: 'warn' },
    completed: { label: 'Completed', tone: 'good' },
    failed: { label: 'Failed', tone: 'bad' },
  };
  const item = map[stage] || { label: stage, tone: 'neutral' as const };
  return <Badge tone={item.tone}>{item.label}</Badge>;
}

export function ValidationBadge({ status }: { status: string }) {
  if (status === 'passed') return <Badge tone="good">Validated · PASS</Badge>;
  if (status === 'unresolved') return <Badge tone="bad">Not approved · unresolved findings</Badge>;
  return <Badge tone="muted">Validation pending</Badge>;
}
