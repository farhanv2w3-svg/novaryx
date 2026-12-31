import { describe, expect, it } from 'vitest';
import { latestStepLabel, STEP_LABELS } from './progress';

const ev = (event_type: string, data: any = {}) => ({ event_type, data });

describe('live step labels', () => {
  it('uses plain friendly labels, not bare words', () => {
    for (const label of Object.values(STEP_LABELS)) {
      expect(label.length).toBeGreaterThan(8);
      expect(label.toLowerCase()).not.toBe('thinking');
      expect(label.toLowerCase()).not.toBe('searching');
      expect(label.toLowerCase()).not.toBe('working');
    }
    expect(STEP_LABELS.research).toBe('Gathering facts…');
    expect(STEP_LABELS.architect).toBe('Shaping your blueprint…');
    expect(STEP_LABELS.revision).toBe('Sharpening the details…');
    expect(STEP_LABELS.critique).toBe('Double checking…');
    expect(STEP_LABELS.tasks).toBe('Lining up the tasks…');
  });

  it('maps each real pipeline event to the step that is really running', () => {
    expect(latestStepLabel([ev('pipeline_started')])).toBe(STEP_LABELS.preparing);
    expect(latestStepLabel([ev('research_started')])).toBe(STEP_LABELS.research);
    expect(latestStepLabel([ev('research_completed')])).toBe(STEP_LABELS.researchDone);
    expect(latestStepLabel([ev('architect_started', { revision: 0 })])).toBe(STEP_LABELS.architect);
    expect(latestStepLabel([ev('architect_started', { revision: 1 })])).toBe(STEP_LABELS.revision);
    expect(latestStepLabel([ev('architect_completed')])).toBe(STEP_LABELS.architectDone);
    expect(latestStepLabel([ev('critique_started')])).toBe(STEP_LABELS.critique);
    expect(latestStepLabel([ev('critique_completed', { decision: 'PASS' })])).toBe(STEP_LABELS.critiquePassed);
    expect(latestStepLabel([ev('critique_completed', { decision: 'FAIL' })])).toBe(STEP_LABELS.critiqueNeedsFixes);
    expect(latestStepLabel([ev('revision_requested')])).toBe(STEP_LABELS.revision);
    expect(latestStepLabel([ev('validation_passed')])).toBe(STEP_LABELS.tasks);
    expect(latestStepLabel([ev('validation_unresolved')])).toBe(STEP_LABELS.unresolved);
    expect(latestStepLabel([ev('pipeline_completed')])).toBe(STEP_LABELS.completed);
    expect(latestStepLabel([ev('pipeline_failed')])).toBe(STEP_LABELS.failed);
  });

  it('takes the newest real step and ignores routine LLM call events', () => {
    const events = [
      ev('pipeline_started'),
      ev('research_started'),
      ev('llm_call', { agent: 'research' }),
      ev('provider_error', { provider: 'x' }),
    ];
    expect(latestStepLabel(events)).toBe(STEP_LABELS.research);
    events.push(ev('research_completed'), ev('architect_started', { revision: 0 }));
    expect(latestStepLabel(events)).toBe(STEP_LABELS.architect);
  });

  it('falls back to the real project stage when no step event exists yet', () => {
    expect(latestStepLabel([], 'generating')).toBe(STEP_LABELS.preparing);
    expect(latestStepLabel(null, 'completed')).toBe(STEP_LABELS.completed);
    expect(latestStepLabel(undefined, 'failed')).toBe(STEP_LABELS.failed);
  });
});
