import { useEffect, useState } from 'react';
import { api, ApiError, downloadExport, fmtDate } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, Notice, Spinner, ValidationBadge } from '../components/ui';
import Markdown from '../components/Markdown';

const SECTIONS = [
  ['overview', 'Overview'],
  ['A', 'A · Project definition'],
  ['B', 'B · Stack selection'],
  ['C', 'C · System architecture'],
  ['D', 'D · Database design'],
  ['E', 'E · API specification'],
  ['F', 'F · User workflows'],
  ['G', 'G · Security and privacy'],
  ['H', 'H · Development roadmap'],
  ['I', 'I · Human vs AI plan'],
  ['J', 'J · Risk analysis'],
  ['K', 'K · Agentic AI design'],
  ['sources', 'Research sources'],
];

const EXPORTS = [
  { kind: 'blueprint.md', label: 'Markdown blueprint' },
  { kind: 'blueprint.json', label: 'JSON blueprint' },
  { kind: 'tasks.md', label: 'Task sheet (Markdown)' },
  { kind: 'tasks.json', label: 'Task sheet (JSON)' },
  { kind: 'research.md', label: 'Research report' },
  { kind: 'validation.md', label: 'Validation report' },
];

export default function BlueprintPage() {
  const { project } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [version, setVersion] = useState<number | null>(null);
  const [view, setView] = useState<'rendered' | 'markdown' | 'json'>('rendered');
  const [error, setError] = useState<string | null>(null);
  const [busyKind, setBusyKind] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    api(`/projects/${project.id}/blueprint${version ? `?version=${version}` : ''}`)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setData(null), setError(err instanceof ApiError ? err.message : 'Could not load blueprint');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.stage, project.validation_status, version]);

  async function download(kind: string) {
    setBusyKind(kind);
    try {
      await downloadExport(project.id, kind, kind);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Export failed');
    } finally {
      setBusyKind(null);
    }
  }

  if (error && !data) {
    return <EmptyState title="No blueprint yet">{error === 'No blueprint has been generated for this project yet' ? 'Finish the conversation and start generation to see the blueprint here.' : error}</EmptyState>;
  }
  if (!data && project.stage === 'generating') return <Spinner label="Generating blueprint…" />;
  if (!data) return <Spinner label="Loading blueprint…" />;

  const versionOptions = data.versions || [];
  const finalStatus = data.is_final ? data.final_validation_status : data.validation_status;

  return (
    <div className="blueprint-page">
      <ErrorBanner message={error} />
      <div className="blueprint-toolbar card">
        <div className="toolbar-group">
          <span className="muted small">Version</span>
          <select value={data.version} onChange={(e) => setVersion(Number(e.target.value))}>
            {versionOptions.map((v: any) => (
              <option key={v.version} value={v.version}>
                v{v.version} {v.is_final ? '(final)' : ''} — {v.validation_status}
              </option>
            ))}
          </select>
          {data.is_final && <ValidationBadge status={finalStatus} />}
          {!data.is_final && <Badge tone="muted">Earlier draft</Badge>}
        </div>
        <div className="segmented" role="tablist">
          <button className={view === 'rendered' ? 'active' : ''} onClick={() => setView('rendered')}>
            Rendered
          </button>
          <button className={view === 'markdown' ? 'active' : ''} onClick={() => setView('markdown')}>
            Markdown
          </button>
          <button className={view === 'json' ? 'active' : ''} onClick={() => setView('json')}>
            JSON
          </button>
        </div>
      </div>

      {data.blueprint?.revision_notes && <Notice tone="info">Revision notes: {data.blueprint.revision_notes}</Notice>}
      {data.is_final && finalStatus !== 'passed' && (
        <Notice tone="bad">This final blueprint was not approved by the Critique Agent. Unresolved critical/major findings are listed in the Validation Report.</Notice>
      )}

      <div className="download-row">
        {EXPORTS.map((ex) => (
          <button key={ex.kind} className="btn btn-sm" onClick={() => download(ex.kind)} disabled={busyKind === ex.kind}>
            {busyKind === ex.kind ? 'Preparing…' : `Download ${ex.label}`}
          </button>
        ))}
      </div>

      {view === 'rendered' && (
        <div className="blueprint-layout">
          <aside className="blueprint-nav card">
            <div className="blueprint-nav-title">Sections</div>
            {SECTIONS.map(([anchor, label]) => (
              <a key={anchor} href={`#sec-${anchor}`} className="blueprint-nav-link">
                {label}
              </a>
            ))}
            <div className="blueprint-nav-meta muted small">
              v{data.version} · {fmtDate(versionOptions.find((v: any) => v.version === data.version)?.created_at)}
            </div>
          </aside>
          <div className="blueprint-content card">
            <Markdown>{data.markdown}</Markdown>
          </div>
        </div>
      )}
      {view === 'markdown' && (
        <Card title="Markdown source">
          <textarea className="code-view" readOnly value={data.markdown} rows={28} />
        </Card>
      )}
      {view === 'json' && (
        <Card title="Structured JSON blueprint">
          <pre className="code-view json-view">{JSON.stringify(data.blueprint, null, 2)}</pre>
        </Card>
      )}
    </div>
  );
}
