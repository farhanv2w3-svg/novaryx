import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, ApiError, DOMAIN_LABELS, fmtDate } from '../lib/api';
import { Badge, EmptyState, ErrorBanner, PageHeader, Progress, Spinner, StageBadge, ValidationBadge } from '../components/ui';

export default function DashboardPage() {
  const [projects, setProjects] = useState<any[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  async function load() {
    try {
      const res = await api<{ projects: any[] }>('/projects');
      setProjects(res.projects);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load projects');
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function remove(id: number, title: string) {
    if (!window.confirm(`Delete project "${title}" and all its data? This cannot be undone.`)) return;
    try {
      await api(`/projects/${id}`, { method: 'DELETE' });
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not delete project');
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="Dashboard"
        subtitle="Your blueprint projects, live progress and validation status."
        actions={
          <Link to="/new" className="btn btn-primary">
            + New project
          </Link>
        }
      />
      <ErrorBanner message={error} />
      {projects === null && !error && <Spinner label="Loading projects…" />}
      {projects && projects.length === 0 && (
        <EmptyState title="No projects yet">
          <p>Start with a rough idea, a problem, an existing app URL or an AI-agent concept. NOVARYX researches it, designs the architecture and validates the blueprint.</p>
          <button className="btn btn-primary" onClick={() => navigate('/new')}>
            Create your first project
          </button>
        </EmptyState>
      )}
      {projects && projects.length > 0 && (
        <div className="project-grid">
          {projects.map((p) => (
            <article key={p.id} className="project-card">
              <div className="project-card-top">
                <Link to={`/projects/${p.id}/conversation`} className="project-title">
                  {p.title}
                </Link>
                <div className="badge-row">
                  <StageBadge stage={p.stage} />
                  {p.has_blueprint !== false && p.stage === 'completed' && <ValidationBadge status={p.validation_status} />}
                </div>
              </div>
              <p className="project-prompt">{p.initial_prompt.length > 180 ? p.initial_prompt.slice(0, 180) + '…' : p.initial_prompt}</p>
              <div className="chip-row">
                {(p.domain || []).map((d: string) => (
                  <Badge key={d} tone="info" >
                    {d} · {DOMAIN_LABELS[d] || d}
                  </Badge>
                ))}
              </div>
              <div className="project-progress">
                <Progress value={p.progress?.progress_percent || 0} />
                <div className="progress-meta">
                  <span>
                    {p.progress?.completed || 0} of {p.progress?.total || 0} tasks completed
                  </span>
                  <span className="muted">Updated {fmtDate(p.updated_at)}</span>
                </div>
              </div>
              <div className="project-actions">
                <Link to={`/projects/${p.id}/conversation`} className="btn btn-sm">
                  Open
                </Link>
                {p.stage === 'completed' && (
                  <>
                    <Link to={`/projects/${p.id}/blueprint`} className="btn btn-sm btn-ghost">
                      Blueprint
                    </Link>
                    <Link to={`/projects/${p.id}/tasks`} className="btn btn-sm btn-ghost">
                      Tasks
                    </Link>
                  </>
                )}
                <button className="btn btn-sm btn-danger-ghost" onClick={() => remove(p.id, p.title)}>
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
