// Plain, friendly progress labels for real NOVARYX steps.
// Each label is tied to a real backend pipeline event or a real request state.
// Do not add a label for work that is not really running.

export const STEP_LABELS = {
  preparing: 'Getting things ready…',
  brief: 'Shaping your idea into a brief…',
  answers: 'Folding in your answers…',
  research: 'Gathering facts…',
  researchDone: 'Facts gathered — shaping your blueprint next…',
  architect: 'Shaping your blueprint…',
  architectDone: 'Blueprint shaped — getting ready to check it…',
  revision: 'Sharpening the details…',
  critique: 'Double checking…',
  critiquePassed: 'Check passed — lining up the tasks…',
  critiqueNeedsFixes: 'Fixes found — sharpening the details…',
  tasks: 'Lining up the tasks…',
  unresolved: 'Wrapping up — some notes are still open…',
  completed: 'All done — your blueprint is ready.',
  failed: 'Something went wrong. Read the note below.',
} as const;

export type StepKey = keyof typeof STEP_LABELS;

// Event types that are real pipeline steps. Routine LLM call events are ignored so the
// label keeps the current pipeline step.
function stepForEvent(eventType: string, data: Record<string, any> | null | undefined): StepKey | null {
  const d = data || {};
  switch (eventType) {
    case 'pipeline_started':
    case 'generation_queued':
      return 'preparing';
    case 'research_started':
      return 'research';
    case 'research_completed':
      return 'researchDone';
    case 'architect_started':
      return Number(d.revision || 0) > 0 ? 'revision' : 'architect';
    case 'architect_completed':
      return 'architectDone';
    case 'critique_started':
      return 'critique';
    case 'critique_completed':
      return d.decision === 'PASS' ? 'critiquePassed' : 'critiqueNeedsFixes';
    case 'revision_requested':
      return 'revision';
    case 'validation_passed':
      return 'tasks';
    case 'validation_unresolved':
      return 'unresolved';
    case 'pipeline_completed':
      return 'completed';
    case 'pipeline_failed':
      return 'failed';
    default:
      return null;
  }
}

/** Find the label for the newest real step event. Events are in time order (oldest first). */
export function latestStepLabel(events: any[] | null | undefined, stage?: string | null): string {
  const list = Array.isArray(events) ? events : [];
  for (let i = list.length - 1; i >= 0; i--) {
    const e = list[i];
    if (!e || typeof e.event_type !== 'string') continue;
    const key = stepForEvent(e.event_type, e.data);
    if (key) return STEP_LABELS[key];
  }
  if (stage === 'completed') return STEP_LABELS.completed;
  if (stage === 'failed') return STEP_LABELS.failed;
  return STEP_LABELS.preparing;
}
