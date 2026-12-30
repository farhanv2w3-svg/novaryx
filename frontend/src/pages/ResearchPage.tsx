import { useEffect, useState } from 'react';
import { api, ApiError, fmtDate, downloadExport } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, Notice, PageHeader, Spinner } from '../components/ui';

export default function ResearchPage() {
  const { project, loading } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    api(`/projects/${project.id}/research`)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load research');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.stage, project.updated_at]);

  async function download() {
    setBusy(true);
    try {
      await downloadExport(project.id, 'research.md', 'research.md');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Export failed');
    } finally {
      setBusy(false);
    }
  }

  if (!data && !error && (loading || project.stage === 'generating')) return <Spinner label="Loading research…" />;
  if (!data) return <ErrorBanner message={error || 'No research available'} />;

  const isMock = (data.sources || []).some((s: any) => s.mock);

  return (
    <div>
      <PageHeader
        title="Research Findings"
        subtitle="Evidence collected by the Research Agent. Every finding cites a collected source with URL, title, date accessed, excerpt and confidence."
        actions={
          (data.findings || []).length > 0 && (
            <button className="btn" onClick={download} disabled={busy}>
              {busy ? 'Preparing…' : 'Export research report'}
            </button>
          )
        }
      />
      {isMock && (
        <Notice tone="warn">
          These are <strong>mock sources</strong> created in mock mode (no live web search). They are clearly labelled and must not be used as real evidence. Configure <code>TAVILY_API_KEY</code> and set <code>LLM_MOCK_MODE=false</code> for live research.
        </Notice>
      )}
      {data.summary && (
        <Card title="Summary">
          <p>{data.summary}</p>
          {(data.gaps || []).length > 0 && (
            <>
              <h4>Research gaps</h4>
              <ul>
                {data.gaps.map((g: string, i: number) => (
                  <li key={i}>{g}</li>
                ))}
              </ul>
            </>
          )}
        </Card>
      )}
      {(data.findings || []).length === 0 ? (
        <EmptyState title="No research findings yet">
          <p>Research findings appear here after the Research Agent runs during blueprint generation.</p>
        </EmptyState>
      ) : (
        <>
          <h2 className="section-title">Findings ({data.findings.length})</h2>
          <div className="finding-list">
            {data.findings.map((f: any) => (
              <article key={f.id} className="finding">
                <div className="finding-head">
                  <span className="finding-id">{f.finding_id}</span>
                  <Badge tone={f.confidence >= 0.7 ? 'good' : f.confidence >= 0.45 ? 'info' : 'warn'}>Confidence {Math.round(f.confidence * 100)}%</Badge>
                  {f.mock && <Badge tone="warn">Mock source</Badge>}
                  <span className="finding-date">Accessed {f.date_accessed}</span>
                </div>
                <p className="finding-desc">{f.description}</p>
                <blockquote className="excerpt">{f.excerpt}</blockquote>
                <div className="finding-meta">
                  <span>
                    <strong>Source:</strong>{' '}
                    <a href={f.source_url} target="_blank" rel="noopener noreferrer nofollow">
                      {f.source_title || f.source_url}
                    </a>
                  </span>
                  <span className="muted break">{f.source_url}</span>
                  <span>
                    <strong>Relevance:</strong> {f.relevance}
                  </span>
                </div>
              </article>
            ))}
          </div>
          <h2 className="section-title">Sources ({data.sources.length})</h2>
          <Card>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>URL</th>
                    <th>Accessed</th>
                    <th>Type</th>
                    <th>Provider</th>
                  </tr>
                </thead>
                <tbody>
                  {data.sources.map((s: any) => (
                    <tr key={s.id}>
                      <td>{s.title}</td>
                      <td className="break">
                        <a href={s.url} target="_blank" rel="noopener noreferrer nofollow">
                          {s.url}
                        </a>
                      </td>
                      <td>{s.date_accessed}</td>
                      <td>
                        <Badge tone={s.source_type === 'official' ? 'good' : 'neutral'}>{s.source_type}</Badge>
                      </td>
                      <td>
                        {s.provider} {s.mock && <Badge tone="warn">mock</Badge>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
