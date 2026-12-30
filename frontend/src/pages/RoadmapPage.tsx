import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, CLASS_LABELS } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, Spinner } from '../components/ui';

export default function RoadmapPage() {
  const { project } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    api(`/projects/${project.id}/blueprint`)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load roadmap');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.stage, project.validation_status]);

  if (error) {
    return <EmptyState title="Roadmap not available">{error === 'No blueprint has been generated for this project yet' ? 'Generate the blueprint first.' : error}</EmptyState>;
  }
  if (!data) return <Spinner label="Loading roadmap…" />;
  const bp = data.blueprint || {};
  const phases = bp.roadmap?.phases || [];
  const tasks = bp.task_sheet || [];
  const humanAi = bp.human_ai_plan?.tasks || [];
  const humanAiById: Record<string, any> = {};
  humanAi.forEach((h: any) => (humanAiById[h.task_id] = h));

  return (
    <div className="stack">
      <div className="callout-row">
        <span>
          Roadmap from blueprint v{data.version}. Track live status and progress in the{' '}
          <Link to="../tasks">Task Tracker</Link>.
        </span>
      </div>
      <div className="phase-grid">
        {phases.map((p: any, i: number) => {
          const phaseTasks = tasks.filter((t: any) => t.phase === p.name);
          return (
            <Card key={i} title={p.name} actions={<Badge tone="info">{phaseTasks.length} tasks</Badge>}>
              <p>{p.goal}</p>
              <dl className="kv">
                <dt>Modules</dt>
                <dd>{(p.modules || []).join(', ') || '—'}</dd>
                <dt>Milestones</dt>
                <dd>
                  <ul>
                    {(p.milestones || []).map((m: string, j: number) => (
                      <li key={j}>{m}</li>
                    ))}
                  </ul>
                </dd>
                <dt>Dependencies</dt>
                <dd>{(p.dependencies || []).join(', ') || 'none'}</dd>
                <dt>Acceptance</dt>
                <dd>{(p.acceptance_criteria || []).join('; ') || '—'}</dd>
                <dt>Effort</dt>
                <dd>{p.effort}</dd>
              </dl>
              {phaseTasks.length > 0 && (
                <div className="phase-tasks">
                  {phaseTasks.map((t: any) => (
                    <div key={t.task_id} className="phase-task">
                      <div className="phase-task-top">
                        <span className="task-id">{t.task_id}</span>
                        <strong>{t.title}</strong>
                      </div>
                      <div className="task-meta">
                        <Badge tone="neutral">Priority: {t.priority}</Badge>
                        <Badge tone="info">Class {t.classification} · {CLASS_LABELS[t.classification] || '—'}</Badge>
                        <span className="muted small">Effort: {t.estimated_effort || '—'}</span>
                        {(t.dependencies || []).length > 0 && <span className="muted small">Depends on: {t.dependencies.join(', ')}</span>}
                      </div>
                      {humanAiById[t.task_id] && (
                        <div className="human-ai-note small">
                          <span>
                            <strong>AI can:</strong> {humanAiById[t.task_id].ai_can_do}
                          </span>
                          <span>
                            <strong>Human verifies:</strong> {humanAiById[t.task_id].human_verifies}
                          </span>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Card>
          );
        })}
      </div>

      <Card title="Human vs AI plan">
        <p>{bp.human_ai_plan?.overview}</p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Task</th>
                <th>Title</th>
                <th>Classification</th>
                <th>AI can do</th>
                <th>Human verifies</th>
                <th>Why</th>
              </tr>
            </thead>
            <tbody>
              {humanAi.map((h: any, i: number) => (
                <tr key={i}>
                  <td>
                    <span className="task-id">{h.task_id}</span>
                  </td>
                  <td>{h.title}</td>
                  <td>
                    <Badge tone={h.classification === 1 || h.classification === 4 ? 'warn' : h.classification === 3 ? 'good' : 'info'}>
                      {h.classification} · {CLASS_LABELS[h.classification] || '—'}
                    </Badge>
                  </td>
                  <td>{h.ai_can_do}</td>
                  <td>{h.human_verifies}</td>
                  <td>{h.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {(bp.risk_analysis?.risks || []).length > 0 && (
        <Card title="Risk analysis">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Risk</th>
                  <th>Severity</th>
                  <th>Likelihood</th>
                  <th>Mitigation</th>
                </tr>
              </thead>
              <tbody>
                {bp.risk_analysis.risks.map((r: any, i: number) => (
                  <tr key={i}>
                    <td>{r.category}</td>
                    <td>{r.description}</td>
                    <td>
                      <Badge tone={r.severity === 'high' ? 'bad' : r.severity === 'medium' ? 'warn' : 'neutral'}>{r.severity}</Badge>
                    </td>
                    <td>{r.likelihood}</td>
                    <td>{r.mitigation}</td>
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
