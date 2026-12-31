import { FormEvent, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, fmtDate } from '../lib/api';
import { latestStepLabel, STEP_LABELS } from '../lib/progress';
import { useProject } from './ProjectLayout';
import { Badge, Card, ErrorBanner, Notice, Spinner } from '../components/ui';

function BriefView({ brief }: { brief: any }) {
  if (!brief) return null;
  return (
    <div className="brief">
      <div className="brief-grid">
        <div>
          <h4>Objective</h4>
          <p>{brief.objective}</p>
        </div>
        <div>
          <h4>Problem</h4>
          <p>{brief.problem_statement}</p>
        </div>
        <div>
          <h4>Target users</h4>
          <ul>
            {(brief.target_users || []).map((u: string, i: number) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4>Key features</h4>
          <ul>
            {(brief.key_features || []).map((u: string, i: number) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4>Constraints</h4>
          <ul>
            {(brief.constraints || []).map((u: string, i: number) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4>Assumptions</h4>
          {(brief.assumptions || []).length === 0 ? (
            <p className="muted">None</p>
          ) : (
            <ul>
              {brief.assumptions.map((u: string, i: number) => (
                <li key={i}>{u}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <div>
        <h4>Original requirements preserved</h4>
        <ul className="small">
          {(brief.original_requirements || []).map((u: string, i: number) => (
            <li key={i}>{u}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export default function ConversationPage() {
  const { project, refresh } = useProject();
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const [progressEvents, setProgressEvents] = useState<any[]>([]);

  // While the pipeline runs, read the real execution events from the backend and show
  // the step that is really happening now.
  useEffect(() => {
    if (project.stage !== 'generating') return undefined;
    let cancelled = false;
    const load = () =>
      api(`/projects/${project.id}/history`)
        .then((res) => {
          if (!cancelled) setProgressEvents(res.events || []);
        })
        .catch(() => {
          /* the project poll still runs; keep the last real step */
        });
    load();
    const timer = window.setInterval(load, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [project.id, project.stage]);

  const messages: any[] = project.messages || [];
  const lastQuestionId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].kind === 'question') return messages[i].id;
    }
    return null;
  }, [messages]);

  const questions: any[] = project.pending_questions || [];
  const awaitingAnswers = project.stage === 'clarifying' && questions.length > 0;

  async function submitAnswers(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const payload = questions.map((q) => ({ question_id: q.id, answer: (answers[q.id] || '').trim() }));
    if (payload.some((a) => a.answer.length < 1)) {
      setError('Please answer every question (short answers are fine).');
      return;
    }
    setBusy(true);
    try {
      await api(`/projects/${project.id}/answers`, { body: { answers: payload } });
      setAnswers({});
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not submit answers');
    } finally {
      setBusy(false);
    }
  }

  async function generate() {
    setError(null);
    setStarting(true);
    try {
      await api(`/projects/${project.id}/generate`, { method: 'POST' });
      setProgressEvents([]);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not start generation');
    } finally {
      setStarting(false);
    }
  }

  const currentStep = latestStepLabel(progressEvents, project.stage);

  return (
    <div className="conversation">
      <ErrorBanner message={error} />
      <div className="chat">
        {messages.map((m) => {
          if (m.role === 'user') {
            return (
              <div key={m.id} className="msg msg-user">
                <div className="msg-meta">You · {fmtDate(m.created_at)}</div>
                <div className="msg-bubble">{m.content}</div>
              </div>
            );
          }
          const data = m.data || {};
          return (
            <div key={m.id} className="msg msg-assistant">
              <div className="msg-meta">NOVARYX Orchestrator · {fmtDate(m.created_at)}</div>
              <div className="msg-bubble">
                {(data.understanding || m.kind === 'question') && <p>{data.understanding || m.content}</p>}
                {m.kind === 'question' && data.source === 'research' && (
                  <p>
                    <Badge tone="warn">Research clarification</Badge> {data.reason}
                  </p>
                )}
                {m.kind === 'question' && (
                  <div className="question-list">
                    {(data.questions || []).map((q: any, i: number) => (
                      <div key={q.id || i} className="question-item">
                        <strong>{q.question}</strong>
                        {q.why && <span className="muted small"> — {q.why}</span>}
                      </div>
                    ))}
                  </div>
                )}
                {m.kind === 'question' && m.id !== lastQuestionId && <div className="muted small">Answered.</div>}
                {m.id === lastQuestionId && awaitingAnswers && (
                  <form className="answer-form" onSubmit={submitAnswers}>
                    {questions.map((q: any) => (
                      <label key={q.id} className="field">
                        <span>{q.question}</span>
                        <textarea rows={2} value={answers[q.id] || ''} onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} placeholder="Your answer" maxLength={4000} />
                      </label>
                    ))}
                    <button className="btn btn-primary" type="submit" disabled={busy}>
                      {busy ? STEP_LABELS.answers : 'Send answers'}
                    </button>
                  </form>
                )}
                {m.kind === 'brief' && (
                  <>
                    <p>{m.content}</p>
                    <BriefView brief={data.brief || project.brief} />
                  </>
                )}
                {m.kind === 'notice' && <p>{m.content}</p>}
              </div>
            </div>
          );
        })}
        {messages.length === 0 && <Spinner label="Preparing conversation…" />}
      </div>

      {project.stage === 'ready' && (
        <Card title="Ready to generate">
          <p>
            The brief is complete. The pipeline runs <strong>Research Agent → Blueprint Architect → Critique &amp; Validation Agent</strong>, with up to {project.system?.max_revisions ?? 3}{' '}
            revisions on FAIL. The AI never marks tasks completed on its own.
          </p>
          <div className="work-status-row">
            <button className="btn btn-primary" onClick={generate} disabled={starting}>
              Generate blueprint
            </button>
            {starting && (
              <div className="work-status" role="status" aria-live="polite">
                <span className="spinner" aria-hidden /> {STEP_LABELS.preparing}
              </div>
            )}
          </div>
        </Card>
      )}
      {project.stage === 'generating' && (
        <Card title="Blueprint generation in progress">
          <div className="generating-row">
            <div className="work-status work-status-lg" role="status" aria-live="polite">
              <span className="spinner" aria-hidden /> {currentStep}
            </div>
          </div>
          <p className="muted small">This is the real step from the agents right now. The page updates automatically. Follow each step live in the Execution History tab.</p>
          <Link to="history" className="btn btn-sm">
            Open execution history
          </Link>
        </Card>
      )}
      {project.stage === 'failed' && (
        <Card title="Generation failed">
          <Notice tone="bad">{project.generation_error || 'The pipeline stopped unexpectedly.'}</Notice>
          {project.brief && (
            <button className="btn btn-primary" onClick={generate}>
              Retry generation
            </button>
          )}
        </Card>
      )}
      {project.stage === 'completed' && (
        <Card title="Blueprint completed" actions={<Badge tone={project.validation_status === 'passed' ? 'good' : 'bad'}>{project.validation_status === 'passed' ? 'Validated · PASS' : 'Unresolved findings'}</Badge>}>
          {project.validation_status === 'passed' ? (
            <p>The blueprint passed independent validation. Open it, review the roadmap and start tracking tasks.</p>
          ) : (
            <Notice tone="warn">The Critique Agent did not approve the final blueprint after the maximum revisions. Unresolved critical and major findings are listed in the Validation Report — the blueprint is not labelled approved.</Notice>
          )}
          <div className="btn-row">
            <Link to="blueprint" className="btn btn-primary">
              View blueprint
            </Link>
            <Link to="tasks" className="btn">
              Task tracker
            </Link>
            <button className="btn btn-ghost" onClick={generate}>
              Regenerate (keeps task progress)
            </button>
          </div>
        </Card>
      )}
    </div>
  );
}
