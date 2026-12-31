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

export function ErrorBanner({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div className="error-banner" role="alert">
      {message}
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
