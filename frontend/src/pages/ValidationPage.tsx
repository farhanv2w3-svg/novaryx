import { useEffect, useState } from 'react';
import { api, ApiError, downloadExport, fmtDate } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, Notice, PageHeader, Progress, Spinner } from '../components/ui';

const SEV_TONE: Record<string, 'bad' | 'warn' | 'neutral'> = { critical: 'bad', major: 'warn', minor: 'neutral' };

export default function ValidationPage() {
  const { project } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    api(`/projects/${project.id}/validation`)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load validation report');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.stage, project.validation_status, project.updated_at]);

  async function download() {
    setBusy(true);
    try {
      await downloadExport(project.id, 'validation.md', 'validation.md');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Export failed');
    } finally {
      setBusy(false);
    }
  }

  if (!data && !error) return <Spinner label="Loading validation report…" />;
  if (!data) return <ErrorBanner message={error} />;

  const status = data.final_validation_status;
  const reports = data.reports || [];
  const passed = status === 'passed';

  return (
    <div>
      <PageHeader
        title="Validation Report"
        subtitle="Independent audit by the Critique and Validation Agent. A blueprint passes only when no critical or major finding remains."
        actions={reports.length > 0 && (
          <button className="btn" onClick={download} disabled={busy}>
            {busy ? 'Preparing…' : 'Export validation report'}
          </button>
        )}
      />
      <ErrorBanner message={error} />
      {reports.length === 0 ? (
        <EmptyState title="No validation yet">
          <p>The Critique Agent audits every blueprint version. Reports appear here after generation.</p>
        </EmptyState>
      ) : (
        <div className="stack">
          <div className={`verdict ${passed ? 'verdict-pass' : 'verdict-fail'}`}>
            <div className="verdict-title">{passed ? 'PASS — blueprint approved' : 'NOT APPROVED — unresolved findings remain'}</div>
            <div className="verdict-sub">
              {passed
                ? 'The final blueprint has no critical or major findings.'
                : 'The Critique Agent returned FAIL and the revision limit was reached. The blueprint is delivered with its unresolved issues listed below; it is never falsely labelled approved.'}
            </div>
            <div className="verdict-meta">
              Versions audited: {reports.length} · Revisions performed: {data.revisions.length} · Maximum revisions allowed: {data.max_revisions}
            </div>
          </div>

          {!passed && (data.unresolved_findings || []).length > 0 && (
            <Card title="Unresolved issues">
              {data.unresolved_findings.map((f: any) => (
                <div key={f.id} className="finding">
                  <div className="finding-head">
                    <Badge tone={SEV_TONE[f.severity] || 'neutral'}>{f.severity}</Badge>
                    <span className="finding-id">{f.id}</span>
                    <span className="muted">{f.category} · {f.affected}</span>
                  </div>
                  <p className="finding-desc">{f.explanation}</p>
                  {f.required_correction && <div className="correction"><strong>Required correction:</strong> {f.required_correction}</div>}
                </div>
              ))}
            </Card>
          )}

          {reports.map((r: any) => {
            const findingList = r.findings || [];
            const blocking = findingList.filter((f: any) => f.severity === 'critical' || f.severity === 'major');
            const minor = findingList.filter((f: any) => f.severity === 'minor');
            return (
              <Card
                key={r.id}
                title={`Audit of blueprint v${r.blueprint_version}`}
                actions={
                  <div className="badge-row">
                    <Badge tone={r.decision === 'PASS' ? 'good' : 'bad'}>{r.decision}</Badge>
                    <span className="muted small">{fmtDate(r.created_at)}</span>
                  </div>
                }
              >
                <p>{r.summary}</p>
                <div className="stat-row">
                  <div className="stat stat-bad">
                    <span className="stat-num">{findingList.filter((f: any) => f.severity === 'critical').length}</span>
                    <span>Critical</span>
                  </div>
                  <div className="stat stat-warn">
                    <span className="stat-num">{findingList.filter((f: any) => f.severity === 'major').length}</span>
                    <span>Major</span>
                  </div>
                  <div className="stat">
                    <span className="stat-num">{minor.length}</span>
                    <span>Minor (non-blocking)</span>
                  </div>
                </div>
                {blocking.length > 0 && (
                  <>
                    <h4>Blocking findings</h4>
                    {blocking.map((f: any) => (
                      <div key={f.id} className="finding">
                        <div className="finding-head">
                          <Badge tone={SEV_TONE[f.severity] || 'neutral'}>{f.severity}</Badge>
                          <span className="finding-id">{f.id}</span>
                          <span className="muted">{f.category} · {f.affected}</span>
                        </div>
                        <p className="finding-desc">{f.explanation}</p>
                        {f.required_correction && <div className="correction"><strong>Required correction:</strong> {f.required_correction}</div>}
                        {f.suggested_improvement && <div className="muted small">Suggested improvement: {f.suggested_improvement}</div>}
                      </div>
                    ))}
                  </>
                )}
                {minor.length > 0 && (
                  <>
                    <h4>Minor / optional improvements</h4>
                    {minor.map((f: any) => (
                      <div key={f.id} className="finding finding-minor">
                        <div className="finding-head">
                          <Badge tone="neutral">minor</Badge>
                          <span className="finding-id">{f.id}</span>
                          <span className="muted">{f.affected}</span>
                        </div>
                        <p className="finding-desc">{f.explanation}</p>
                        {f.suggested_improvement && <div className="muted small">Suggestion: {f.suggested_improvement}</div>}
                      </div>
                    ))}
                  </>
                )}
                {(r.requirements_coverage || []).length > 0 && (
                  <>
                    <h4>Requirement coverage</h4>
                    <div className="table-wrap">
                      <table className="table table-sm">
                        <thead>
                          <tr>
                            <th>Requirement</th>
                            <th>Covered</th>
                            <th>Where</th>
                          </tr>
                        </thead>
                        <tbody>
                          {r.requirements_coverage.map((c: any, i: number) => (
                            <tr key={i}>
                              <td>{c.requirement}</td>
                              <td>{c.covered ? <Badge tone="good">Yes</Badge> : <Badge tone="bad">No</Badge>}</td>
                              <td>{c.where}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </Card>
            );
          })}

          {(data.revisions || []).length > 0 && (
            <Card title="Revision history">
              <div className="timeline">
                {data.revisions.map((r: any, i: number) => (
                  <div key={r.id} className="timeline-item">
                    <div className="timeline-dot" />
                    <div>
                      <div className="timeline-title">
                        Revision {i + 1}: v{r.from_version} → v{r.to_version}
                      </div>
                      <div className="timeline-body">{r.changes_summary}</div>
                      <div className="muted small">{fmtDate(r.created_at)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card title="Blueprint versions">
            {data.versions.map((v: any) => (
              <div key={v.version} className="version-row">
                <div className="version-head">
                  <strong>v{v.version}</strong>
                  <Badge tone={v.validation_status === 'passed' ? 'good' : v.validation_status === 'pending' ? 'muted' : 'bad'}>{v.validation_status}</Badge>
                  {v.is_final && <Badge tone="info">Final</Badge>}
                </div>
                {v.revision_notes && <p className="small">{v.revision_notes}</p>}
              </div>
            ))}
          </Card>
        </div>
      )}
    </div>
  );
}
