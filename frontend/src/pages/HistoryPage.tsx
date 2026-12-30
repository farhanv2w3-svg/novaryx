import { useEffect, useState } from 'react';
import { api, ApiError, fmtDate, fmtNumber } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, Spinner } from '../components/ui';

const EVENT_TONE: Record<string, 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'muted'> = {
  pipeline_started: 'info',
  project_created: 'muted',
  orchestrator_questions: 'info',
  brief_created: 'good',
  research_started: 'info',
  research_completed: 'good',
  research_clarification: 'warn',
  architect_started: 'info',
  architect_completed: 'good',
  critique_started: 'info',
  critique_completed: 'info',
  validation_passed: 'good',
  revision_requested: 'warn',
  validation_unresolved: 'bad',
  pipeline_completed: 'good',
  pipeline_failed: 'bad',
  llm_call: 'muted',
  llm_retry: 'warn',
  llm_malformed: 'warn',
  rate_limit: 'warn',
  invalid_key: 'bad',
  provider_error: 'warn',
  provider_skipped: 'warn',
  provider_unavailable: 'bad',
};

export default function HistoryPage() {
  const { project } = useProject();
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showLlm, setShowLlm] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api(`/projects/${project.id}/history`)
        .then((res) => {
          if (!cancelled) setData(res);
        })
        .catch((err) => {
          if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load history');
        });
    load();
    let timer: number | undefined;
    if (project.stage === 'generating') {
      timer = window.setInterval(load, 1500);
    }
    return () => {
      cancelled = true;
      if (timer) window.clearInterval(timer);
    };
  }, [project.id, project.stage]);

  if (!data && !error) return <Spinner label="Loading execution history…" />;
  if (!data) return <ErrorBanner message={error} />;

  const events = (data.events || []).filter((e: any) => showLlm || !['llm_call'].includes(e.event_type));
  const llmEvents = (data.events || []).filter((e: any) => e.event_type === 'llm_call' || e.event_type.startsWith('provider') || e.event_type.includes('retry') || e.event_type.includes('rate'));

  return (
    <div className="stack">
      <ErrorBanner message={error} />
      <div className="callout-row">
        <span>
          Full trace of this project: orchestrator decisions, agent invocations, provider/model used, retries, rate-limit events and validation outcomes. Secrets and raw prompts are never logged.
        </span>
        <label className="check">
          <input type="checkbox" checked={showLlm} onChange={(e) => setShowLlm(e.target.checked)} /> Show routine LLM call events
        </label>
      </div>

      {(data.executions || []).length === 0 ? (
        <EmptyState title="No agent executions yet">
          <p>Events from the orchestrator and the Research, Architect and Critique agents will appear here.</p>
        </EmptyState>
      ) : (
        <>
          <Card title="Agent executions">
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Agent</th>
                    <th>Attempt</th>
                    <th>Status</th>
                    <th>Provider / model</th>
                    <th>Started</th>
                    <th>Duration</th>
                    <th>Tokens (in / out)</th>
                  </tr>
                </thead>
                <tbody>
                  {data.executions.map((x: any) => (
                    <tr key={x.id}>
                      <td>
                        <Badge tone={x.agent === 'critique' ? 'warn' : x.agent === 'architect' ? 'info' : x.agent === 'research' ? 'good' : 'neutral'}>{x.agent}</Badge>
                      </td>
                      <td>v{x.attempt}</td>
                      <td>
                        <Badge tone={x.status === 'completed' ? 'good' : x.status === 'failed' ? 'bad' : 'warn'}>{x.status}</Badge>
                      </td>
                      <td>{x.provider || '—'} {x.model ? <span className="muted">/ {x.model}</span> : null}</td>
                      <td>{fmtDate(x.started_at)}</td>
                      <td>{x.duration_ms !== null && x.duration_ms !== undefined ? `${x.duration_ms} ms` : '—'}</td>
                      <td>
                        {fmtNumber(x.prompt_tokens)} / {fmtNumber(x.completion_tokens)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title={`Activity timeline (${events.length} events${showLlm ? '' : `, ${llmEvents.length} routine LLM events hidden`})`}>
            <div className="timeline">
              {events.map((e: any) => {
                const d = e.data || {};
                return (
                  <div key={e.id} className="timeline-item">
                    <div className={`timeline-dot dot-${EVENT_TONE[e.event_type] || 'neutral'}`} />
                    <div className="timeline-content">
                      <div className="timeline-head">
                        <Badge tone={EVENT_TONE[e.event_type] || 'neutral'}>{e.event_type}</Badge>
                        <span className="timeline-stage">{e.stage}</span>
                        <span className="muted small">{fmtDate(e.created_at)}</span>
                      </div>
                      <div className="timeline-title">{e.message}</div>
                      {d.decision && (
                        <div className="timeline-body">
                          Decision: <strong>{d.decision}</strong> · critical {d.critical ?? 0}, major {d.major ?? 0}, minor {d.minor ?? 0}
                        </div>
                      )}
                      {d.findings && Array.isArray(d.findings) && d.findings.length > 0 && (
                        <ul className="small timeline-list">
                          {d.findings.map((f: any, i: number) => (
                            <li key={i}>
                              <strong>[{f.severity}] {f.affected}</strong>: {f.explanation}
                            </li>
                          ))}
                        </ul>
                      )}
                      {d.provider && e.event_type !== 'llm_call' && (
                        <div className="timeline-body small muted">
                          {d.provider}/{d.model} {d.cooldown_seconds ? `· cooldown ${d.cooldown_seconds}s` : ''} {d.error_type ? `· ${d.error_type}` : ''}
                        </div>
                      )}
                      {e.event_type === 'llm_call' && (
                        <div className="timeline-body small muted">
                          {d.provider}/{d.model} · {d.input_tokens} in / {d.output_tokens} out · {d.latency_ms} ms · retries {d.retries ?? 0} · repairs {d.repairs ?? 0}
                        </div>
                      )}
                      {d.queries && (
                        <div className="timeline-body small muted">
                          Queries: {Array.isArray(d.queries) ? d.queries.join(' | ') : d.queries}
                        </div>
                      )}
                      {d.reasons && (
                        <div className="timeline-body small muted">
                          Reasons: {Array.isArray(d.reasons) ? d.reasons.join('; ') : d.reasons}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
