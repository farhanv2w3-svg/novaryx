import { FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, ApiError } from '../lib/api';
import { STEP_LABELS } from '../lib/progress';
import { ErrorBanner, PageHeader } from '../components/ui';

const TYPES = [
  { value: 'idea', label: 'Rough idea', hint: 'A new product or tool concept' },
  { value: 'problem', label: 'Problem to solve', hint: 'Describe the pain and who has it' },
  { value: 'existing_system', label: 'Existing system', hint: 'Improve or extend an app you already have' },
  { value: 'feature_request', label: 'Feature request', hint: 'A new capability for an existing product' },
  { value: 'workflow', label: 'Workflow requirement', hint: 'Personal, business or team process to automate' },
  { value: 'agent_idea', label: 'AI-agent idea', hint: 'Multi-agent or tool-using AI system' },
];

export default function NewProjectPage() {
  const navigate = useNavigate();
  const [projectType, setProjectType] = useState('idea');
  const [prompt, setPrompt] = useState('');
  const [title, setTitle] = useState('');
  const [existingUrl, setExistingUrl] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (prompt.trim().length < 5) {
      setError('Describe your idea in at least a few words.');
      return;
    }
    setBusy(true);
    try {
      const body: any = { prompt: prompt.trim(), project_type: projectType };
      if (title.trim()) body.title = title.trim();
      if (existingUrl.trim()) body.existing_url = existingUrl.trim();
      const project = await api('/projects', { body });
      navigate(`/projects/${project.id}/conversation`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create the project.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page page-narrow">
      <PageHeader title="New Project" subtitle="Describe what you want to build. The central AI orchestrator asks a few focused questions when needed, then hands a structured brief to the specialist agents." />
      <form className="card form-card" onSubmit={submit}>
        <div className="card-body">
          <ErrorBanner message={error} />
          <div className="field">
            <span>What are you starting from?</span>
            <div className="type-grid">
              {TYPES.map((t) => (
                <button type="button" key={t.value} className={`type-option ${projectType === t.value ? 'active' : ''}`} onClick={() => setProjectType(t.value)}>
                  <strong>{t.label}</strong>
                  <span>{t.hint}</span>
                </button>
              ))}
            </div>
          </div>
          <label className="field">
            <span>Describe your idea or requirement</span>
            <textarea
              required
              rows={7}
              maxLength={20000}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Example: A multi-agent assistant for small accounting firms that reads client emails, extracts invoice data, flags anomalies for human approval and drafts replies."
            />
            <small className="muted">{prompt.length} / 20000 characters. Mention the goal, who uses it, core features and any constraints.</small>
          </label>
          <div className="form-row">
            <label className="field">
              <span>Project title (optional)</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="The orchestrator proposes one if left empty" />
            </label>
            <label className="field">
              <span>Existing app URL (optional)</span>
              <input value={existingUrl} onChange={(e) => setExistingUrl(e.target.value)} maxLength={2000} placeholder="https://…" />
              <small className="muted">Public http(s) URLs only. Local and private addresses are rejected.</small>
            </label>
          </div>
          <div className="form-actions">
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? 'Starting…' : 'Start conversation'}
            </button>
          </div>
          {busy && (
            <div className="work-status" role="status" aria-live="polite">
              <span className="spinner" aria-hidden /> {STEP_LABELS.brief}
            </div>
          )}
        </div>
      </form>
      <p className="muted small">NOVARYX produces blueprints, architecture documents and task sheets. It does not generate application code or deploy software.</p>
    </div>
  );
}
