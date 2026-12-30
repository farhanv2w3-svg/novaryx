import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useOutletContext, useParams } from 'react-router-dom';
import { api, ApiError, DOMAIN_LABELS } from '../lib/api';
import { ErrorBanner, Progress, Spinner, StageBadge, ValidationBadge } from '../components/ui';

export type ProjectContext = { project: any; refresh: () => Promise<void>; loading: boolean };

export function useProject(): ProjectContext {
  return useOutletContext<ProjectContext>();
}

const TABS = [
  { to: 'conversation', label: 'AI Conversation' },
  { to: 'research', label: 'Research Findings' },
  { to: 'blueprint', label: 'Technical Blueprint' },
  { to: 'architecture', label: 'Architecture' },
  { to: 'roadmap', label: 'Development Roadmap' },
  { to: 'tasks', label: 'Task Tracker' },
  { to: 'validation', label: 'Validation Report' },
  { to: 'history', label: 'Execution History' },
];

export default function ProjectLayout() {
  const { projectId } = useParams();
  const [project, setProject] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const timer = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const data = await api(`/projects/${projectId}`);
      setProject(data);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load project');
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    setProject(null);
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (project?.stage === 'generating') {
      timer.current = window.setInterval(() => refresh(), 1500);
      return () => {
        if (timer.current) window.clearInterval(timer.current);
      };
    }
    return undefined;
  }, [project?.stage, refresh]);

  if (loading && !project) {
    return (
      <div className="page">
        <Spinner label="Loading project…" />
      </div>
    );
  }
  if (!project) {
    return (
      <div className="page">
        <ErrorBanner message={error || 'Project not found'} />
        <Link to="/" className="btn">
          Back to dashboard
        </Link>
      </div>
    );
  }

  return (
    <div className="page project-page">
      <div className="project-head">
        <div className="project-head-top">
          <Link to="/" className="back-link">
            ← Dashboard
          </Link>
          <div className="badge-row">
            <StageBadge stage={project.stage} />
            {project.stage === 'completed' && <ValidationBadge status={project.validation_status} />}
          </div>
        </div>
        <h1>{project.title}</h1>
        <div className="chip-row">
          {(project.domain || []).map((d: string) => (
            <span key={d} className="chip">
              {d} · {DOMAIN_LABELS[d] || d}
            </span>
          ))}
          {project.system?.mock_mode && <span className="chip chip-warn">Mock mode</span>}
          {project.system?.free_only_mode && <span className="chip">Free-only mode</span>}
        </div>
        <div className="project-progress-row">
          <Progress value={project.progress?.progress_percent || 0} />
          <span className="muted small">
            {project.progress?.completed || 0}/{project.progress?.total || 0} tasks · {project.progress?.in_progress || 0} in progress · {project.progress?.blocked || 0} blocked
          </span>
        </div>
      </div>
      <nav className="tabs project-tabs">
        {TABS.map((t) => (
          <NavLink key={t.to} to={t.to} className={({ isActive }) => `tab ${isActive ? 'active' : ''}`}>
            {t.label}
          </NavLink>
        ))}
      </nav>
      <ErrorBanner message={error} />
      <Outlet context={{ project, refresh, loading } satisfies ProjectContext} />
    </div>
  );
}
