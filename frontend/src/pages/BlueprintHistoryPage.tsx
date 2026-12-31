import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, fmtDate } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Card, EmptyState, ErrorBanner, Notice, PageHeader, Spinner, ValidationBadge } from '../components/ui';

export default function BlueprintHistoryPage() {
  const { signedIn } = useAuth();
  const [projects, setProjects] = useState<any[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<{ projects: any[] }>('/projects')
      .then((res) => {
        if (!cancelled) {
          setProjects(res.projects);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load history');
      });
    return () => {
      cancelled = true;
    };
  }, [signedIn]);

  const blueprints = (projects || []).filter((p) => p.has_blueprint);

  return (
    <div className="page">
      <PageHeader title="History" subtitle="Your saved blueprints. Click a blueprint name to open and read the full blueprint." />
      <ErrorBanner message={error} />
      {!signedIn && (
        <Notice tone="info">
          You are signed out. Your blueprints are saved here. Sign in or create an account to keep them in your account — they move with you automatically.
        </Notice>
      )}
      {projects === null && !error && <Spinner label="Loading history…" />}
      {projects !== null && blueprints.length === 0 && (
        <EmptyState title="No saved blueprints yet">
          <p>Generate a blueprint for a project. It will appear here with its name as soon as it is ready.</p>
          <Link to="/new" className="btn btn-primary">
            Start a new project
          </Link>
        </EmptyState>
      )}
      {blueprints.length > 0 && (
        <Card title={`Saved blueprints (${blueprints.length})`}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Blueprint name</th>
                  <th>Validation</th>
                  <th>Updated</th>
                </tr>
              </thead>
              <tbody>
                {blueprints.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <Link to={`/projects/${p.id}/blueprint`} className="history-blueprint-name">
                        {p.title}
                      </Link>
                    </td>
                    <td>
                      <ValidationBadge status={p.validation_status} />
                    </td>
                    <td>{fmtDate(p.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
