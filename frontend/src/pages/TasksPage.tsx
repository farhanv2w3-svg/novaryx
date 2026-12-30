import { useEffect, useMemo, useState } from 'react';
import { api, ApiError, CLASS_LABELS, fmtDate, STATUS_LABELS } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, Notice, Progress, Spinner } from '../components/ui';

const STATUSES = ['not_started', 'in_progress', 'blocked', 'completed', 'needs_review'];
const STATUS_TONE: Record<string, 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'muted'> = {
  not_started: 'muted',
  in_progress: 'info',
  blocked: 'bad',
  completed: 'good',
  needs_review: 'warn',
};

function TaskRow({ task, projectId, locked, onSaved }: { task: any; projectId: number; locked: boolean; onSaved: (data: any) => void }) {
  const [status, setStatus] = useState(task.status);
  const [notes, setNotes] = useState(task.notes || '');
  const [blocker, setBlocker] = useState(task.blocker || '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState<any[] | null>(null);

  useEffect(() => {
    setStatus(task.status);
    setNotes(task.notes || '');
    setBlocker(task.blocker || '');
  }, [task.status, task.notes, task.blocker]);

  const dirty = status !== task.status || notes !== (task.notes || '') || blocker !== (task.blocker || '');

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const res = await api(`/projects/${projectId}/tasks/${encodeURIComponent(task.task_id)}`, {
        method: 'PATCH',
        body: { status, notes, blocker },
      });
      onSaved(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save task');
    } finally {
      setSaving(false);
    }
  }

  async function loadHistory() {
    if (showHistory) {
      setShowHistory(false);
      return;
    }
    setShowHistory(true);
    try {
      const res = await api(`/projects/${projectId}/tasks/${encodeURIComponent(task.task_id)}/history`);
      setHistory(res.history || []);
    } catch {
      setHistory([]);
    }
  }

  return (
    <article className={`task-card ${task.status === 'completed' ? 'task-done' : ''}`}>
      <div className="task-head">
        <div className="task-title-wrap">
          <span className="task-id">{task.task_id}</span>
          <h3>{task.title}</h3>
        </div>
        <div className="badge-row">
          <Badge tone={STATUS_TONE[task.status] || 'neutral'}>{STATUS_LABELS[task.status] || task.status}</Badge>
          <Badge tone={task.priority === 'critical' ? 'bad' : task.priority === 'high' ? 'warn' : 'neutral'}>Priority: {task.priority}</Badge>
          <Badge tone={task.classification === 1 || task.classification === 4 ? 'warn' : 'info'}>
            {task.classification} · {CLASS_LABELS[task.classification] || task.classification_label}
          </Badge>
        </div>
      </div>
      <p className="task-desc">{task.description}</p>
      <div className="task-info-grid">
        <div>
          <span className="label">Phase</span> {task.phase}
        </div>
        <div>
          <span className="label">Effort</span> {task.estimated_effort || '—'}
        </div>
        <div>
          <span className="label">Depends on</span> {(task.dependencies || []).length ? task.dependencies.join(', ') : 'none'}
        </div>
        <div>
          <span className="label">Tools</span> {(task.required_tools || []).length ? task.required_tools.join(', ') : '—'}
        </div>
      </div>
      {(task.acceptance_criteria || []).length > 0 && (
        <div className="task-acceptance">
          <span className="label">Acceptance criteria</span>
          <ul>
            {task.acceptance_criteria.map((c: string, i: number) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </div>
      )}
      <ErrorBanner message={error} />
      <div className="task-edit">
        <label className="field field-inline">
          <span>Status</span>
          <select value={status} onChange={(e) => setStatus(e.target.value)} disabled={locked}>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Notes</span>
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} placeholder=" Decisions, links, review notes…" disabled={locked} />
        </label>
        <label className="field">
          <span>Blocker (optional)</span>
          <input value={blocker} onChange={(e) => setBlocker(e.target.value)} maxLength={2000} placeholder="What is blocking this task?" disabled={locked} />
        </label>
        <div className="task-actions">
          <button className="btn btn-primary btn-sm" onClick={save} disabled={!dirty || saving || locked}>
            {saving ? 'Saving…' : 'Save changes'}
          </button>
          {task.status === 'completed' && !locked && (
            <button
              className="btn btn-sm"
              onClick={() => {
                setStatus('in_progress');
              }}
              title="Reopen this completed task"
            >
              Reopen task
            </button>
          )}
          <button className="btn btn-ghost btn-sm" onClick={loadHistory}>
            {showHistory ? 'Hide history' : 'Status history'}
          </button>
          {dirty && <span className="muted small">Unsaved changes</span>}
        </div>
        {showHistory && (
          <div className="task-history">
            {history === null ? (
              <span className="muted small">Loading…</span>
            ) : history.length === 0 ? (
              <span className="muted small">No status changes recorded yet.</span>
            ) : (
              history.map((h, i) => (
                <div key={i} className="task-history-row">
                  <span className="muted small">{fmtDate(h.created_at)}</span>{' '}
                  <span>
                    {h.from_status ? `${STATUS_LABELS[h.from_status] || h.from_status} → ` : ''}
                    <strong>{STATUS_LABELS[h.to_status] || h.to_status}</strong>
                  </span>
                  {h.note && <span className="muted small"> · {h.note}</span>}
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </article>
  );
}

export default function TasksPage() {
  const { project, refresh } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState('all');
  const [phaseFilter, setPhaseFilter] = useState('all');
  const [search, setSearch] = useState('');

  useEffect(() => {
    let cancelled = false;
    setData(null);
    api(`/projects/${project.id}/tasks`)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load tasks');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.blueprint_version, project.stage]);

  const phases = useMemo(() => Array.from(new Set<string>((data?.tasks || []).map((t: any) => t.phase))), [data]);
  const filtered = useMemo(() => {
    return (data?.tasks || []).filter((t: any) => {
      if (statusFilter !== 'all' && t.status !== statusFilter) return false;
      if (phaseFilter !== 'all' && t.phase !== phaseFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        if (!`${t.task_id} ${t.title} ${t.description} ${t.notes}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [data, statusFilter, phaseFilter, search]);

  if (!data && !error) return <Spinner label="Loading task tracker…" />;
  if (!data) {
    return (
      <EmptyState title="Task tracker">
        <p>{error === 'No tasks' ? error : error || 'Tasks appear after blueprint generation.'}</p>
      </EmptyState>
    );
  }
  const prog = data.progress || {};
  const tasks = data.tasks || [];
  if (tasks.length === 0) {
    return (
      <EmptyState title="No tasks yet">
        <p>The blueprint task sheet is still being prepared. Tasks and progress appear here after generation completes.</p>
      </EmptyState>
    );
  }
  const locked = project.stage === 'generating';

  return (
    <div className="stack">
      {project.validation_status !== 'passed' && project.stage === 'completed' && (
        <Notice tone="warn">The blueprint has unresolved validation findings. Task progress is tracked normally, but review the Validation Report before building.</Notice>
      )}
      {locked && <Notice tone="info">Blueprint regeneration is running. Task editing is paused until it finishes; existing progress is preserved for tasks with the same ID.</Notice>}
      <ErrorBanner message={error} />
      <Card title="Project progress">
        <div className="progress-overview">
          <div className="big-progress">
            <div className="big-num">{prog.progress_percent ?? 0}%</div>
            <div className="muted small">computed from task statuses only</div>
            <Progress value={prog.progress_percent || 0} label="" />
          </div>
          <div className="stat-row">
            <div className="stat">
              <span className="stat-num">{prog.total ?? 0}</span>
              <span>Total</span>
            </div>
            <div className="stat stat-good">
              <span className="stat-num">{prog.completed ?? 0}</span>
              <span>Completed</span>
            </div>
            <div className="stat stat-info">
              <span className="stat-num">{prog.in_progress ?? 0}</span>
              <span>In progress</span>
            </div>
            <div className="stat stat-bad">
              <span className="stat-num">{prog.blocked ?? 0}</span>
              <span>Blocked</span>
            </div>
            <div className="stat stat-warn">
              <span className="stat-num">{prog.needs_review ?? 0}</span>
              <span>Needs review</span>
            </div>
            <div className="stat">
              <span className="stat-num">{prog.not_started ?? 0}</span>
              <span>Not started</span>
            </div>
            <div className="stat">
              <span className="stat-num">{prog.pending ?? 0}</span>
              <span>Pending (not completed)</span>
            </div>
          </div>
        </div>
        {(prog.phases || []).length > 0 && (
          <div className="phase-progress-list">
            {(prog.phases || []).map((ph: any) => (
              <div key={ph.phase} className="phase-progress">
                <div className="phase-progress-head">
                  <span>{ph.phase}</span>
                  <span className="muted small">
                    {ph.completed}/{ph.total} completed · {ph.progress_percent}%
                  </span>
                </div>
                <Progress value={ph.progress_percent} label="" />
              </div>
            ))}
          </div>
        )}
        <p className="muted small">NOVARYX never marks tasks as completed on your behalf. Only your updates change progress. Reopening a completed task lowers progress again.</p>
      </Card>

      <div className="filter-row">
        <input className="search" placeholder="Search tasks…" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="all">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {STATUS_LABELS[s]} ({prog[`${s}`] ?? 0})
            </option>
          ))}
        </select>
        <select value={phaseFilter} onChange={(e) => setPhaseFilter(e.target.value)}>
          <option value="all">All phases</option>
          {phases.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <span className="muted small">
          Showing {filtered.length} of {tasks.length}
        </span>
      </div>

      {filtered.length === 0 ? (
        <EmptyState title="No tasks match the filters" />
      ) : (
        <div className="task-list">
          {filtered.map((t: any) => (
            <TaskRow key={t.task_id} task={t} projectId={project.id} locked={locked} onSaved={(res) => {
              setData((prev: any) => ({ ...prev, tasks: res.tasks, progress: res.progress }));
              refresh();
            }} />
          ))}
        </div>
      )}
    </div>
  );
}
