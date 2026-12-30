import { useEffect, useState } from 'react';
import { api, ApiError } from '../lib/api';
import { useProject } from './ProjectLayout';
import { Badge, Card, EmptyState, ErrorBanner, KeyValue, Spinner } from '../components/ui';
import Mermaid from '../components/Mermaid';

export default function ArchitecturePage() {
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
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Could not load architecture');
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.stage, project.validation_status]);

  if (error) {
    return <EmptyState title="Architecture not available">{error === 'No blueprint has been generated for this project yet' ? 'Generate the blueprint first.' : error}</EmptyState>;
  }
  if (!data) return <Spinner label="Loading architecture…" />;
  const bp = data.blueprint || {};
  const arch = bp.architecture || {};
  const db = bp.database || {};
  const apiSpec = bp.api || {};
  const ad = bp.agentic_design;

  return (
    <div className="stack">
      <ErrorBanner message={error} />
      <Card title="System overview" actions={<Badge tone="info">v{data.version}</Badge>}>
        <p>{arch.overview}</p>
        <div className="kv-grid">
          <KeyValue label="Auth flow">{arch.auth_flow}</KeyValue>
          <KeyValue label="Integration flow">{arch.integration_flow}</KeyValue>
          <KeyValue label="Error handling">{arch.error_handling}</KeyValue>
          <KeyValue label="Deployment">{arch.deployment}</KeyValue>
        </div>
      </Card>

      <Card title="Components">
        <div className="component-grid">
          {(arch.components || []).map((c: any, i: number) => (
            <div key={i} className="component">
              <div className="component-name">{c.name}</div>
              <div className="component-tech">{c.technology}</div>
              <p>{c.responsibility}</p>
              {(c.interfaces || []).length > 0 && (
                <div className="chip-row">
                  {c.interfaces.map((it: string, j: number) => (
                    <span key={j} className="chip">
                      {it}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>

      {(arch.mermaid_diagrams || []).length > 0 && (
        <div className="stack">
          {(arch.mermaid_diagrams || []).map((d: any, i: number) => (
            <Card key={i} title={`Diagram: ${d.title}`}>
              <Mermaid chart={d.code} />
              <details className="details">
                <summary>Diagram source</summary>
                <pre className="code-view">{d.code}</pre>
              </details>
            </Card>
          ))}
        </div>
      )}

      <Card title="Data flow">
        <ol className="steps">
          {(arch.data_flow || []).map((s: string, i: number) => (
            <li key={i}>{s}</li>
          ))}
        </ol>
      </Card>

      <Card title="Database design">
        <p>{db.overview}</p>
        <div className="table-grid">
          {(db.tables || []).map((t: any, i: number) => (
            <div key={i} className="db-table">
              <h3>{t.name}</h3>
              <div className="table-wrap">
                <table className="table table-sm">
                  <thead>
                    <tr>
                      <th>Column</th>
                      <th>Type</th>
                      <th>Constraints</th>
                      <th>Description</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(t.columns || []).map((c: any, j: number) => (
                      <tr key={j}>
                        <td>
                          <code>{c.name}</code>
                        </td>
                        <td>{c.type}</td>
                        <td>{c.constraints}</td>
                        <td>{c.description}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mini-meta">
                <span>
                  <strong>PK:</strong> {t.primary_key}
                </span>
                <span>
                  <strong>FK:</strong> {(t.foreign_keys || []).join(', ') || 'none'}
                </span>
                <span>
                  <strong>Indexes:</strong> {(t.indexes || []).join(', ') || 'none'}
                </span>
              </div>
            </div>
          ))}
        </div>
        {db.migration_plan && <p className="muted">{db.migration_plan}</p>}
      </Card>

      <Card title="API specification">
        <p>{apiSpec.overview}</p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Method</th>
                <th>Path</th>
                <th>Purpose</th>
                <th>Auth</th>
                <th>Validation</th>
                <th>Rate limit</th>
              </tr>
            </thead>
            <tbody>
              {(apiSpec.endpoints || []).map((e: any, i: number) => (
                <tr key={i}>
                  <td>
                    <Badge tone="info">{e.method}</Badge>
                  </td>
                  <td>
                    <code>{e.path}</code>
                  </td>
                  <td>{e.purpose}</td>
                  <td>{e.auth}</td>
                  <td>{(e.validation_rules || []).join('; ')}</td>
                  <td>{e.rate_limit}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {ad && (
        <Card title="Agentic AI design">
          <div className="kv-grid">
            <KeyValue label="Orchestrator architecture">{ad.orchestrator_architecture}</KeyValue>
            <KeyValue label="Agent responsibilities">
              <ul>
                {(ad.agent_responsibilities || []).map((x: string, i: number) => (
                  <li key={i}>{x}</li>
                ))}
              </ul>
            </KeyValue>
            <KeyValue label="Communication protocol">{ad.communication_protocol}</KeyValue>
            <KeyValue label="Memory architecture">{ad.memory_architecture}</KeyValue>
            <KeyValue label="Context management">{ad.context_management}</KeyValue>
            <KeyValue label="Human approval">{ad.human_approval}</KeyValue>
            <KeyValue label="Tool failure handling">{ad.tool_failure_handling}</KeyValue>
            <KeyValue label="Retry policy">{ad.retry_policy}</KeyValue>
            <KeyValue label="Loop prevention">{ad.loop_prevention}</KeyValue>
            <KeyValue label="Model selection">{ad.model_selection}</KeyValue>
            <KeyValue label="Token / cost estimate">{ad.token_cost_estimate}</KeyValue>
            <KeyValue label="Prompt-injection security">{ad.security_prompt_injection}</KeyValue>
          </div>
        </Card>
      )}
    </div>
  );
}
