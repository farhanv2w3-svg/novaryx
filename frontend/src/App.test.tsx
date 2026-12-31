import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from './App';
import { AuthProvider } from './lib/auth';

const GUEST = { id: 1, email: 'guest-x@guest.novaryx.local', name: 'Guest', role: 'guest' };
const OWNER = { id: 2, email: 'owner@example.com', name: 'Owner', role: 'user' };
const BLUEPRINT_NAME = 'Invoice Triage Blueprint';

function summary() {
  return {
    id: 1,
    title: BLUEPRINT_NAME,
    initial_prompt: 'An invoice triage agent',
    domain: ['B'],
    project_type: 'idea',
    stage: 'completed',
    validation_status: 'passed',
    created_at: '2026-12-30T10:00:00Z',
    updated_at: '2026-12-30T10:00:00Z',
    progress: { total: 2, completed: 0, in_progress: 0, blocked: 0, progress_percent: 0 },
    has_blueprint: true,
  };
}

type MockState = {
  guestProjects: any[];
  accountProjects: any[];
  historyEvents: any[];
  calls: { url: string; method: string; auth: string | null; body: any }[];
};

function makeFetch(state: MockState) {
  return vi.fn(async (input: any, init: RequestInit = {}) => {
    const url = String(input);
    const method = (init.method || 'GET').toUpperCase();
    const headers = (init.headers || {}) as Record<string, string>;
    let body: any = null;
    if (typeof init.body === 'string') {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    state.calls.push({ url, method, auth: headers.Authorization || null, body });
    const reply = (data: any, status = 200) =>
      new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
    const auth = headers.Authorization || '';
    const isAccount = auth === 'Bearer real-token';
    const path = url.split('?')[0];

    if (method === 'POST' && path === '/api/auth/guest') return reply({ token: 'guest-token', user: GUEST }, 201);
    if (method === 'GET' && path === '/api/auth/me') {
      return isAccount ? reply({ user: OWNER }) : reply({ error: { code: 'unauthorized', message: 'Authentication required' } }, 401);
    }
    if (method === 'POST' && path === '/api/auth/login') return reply({ token: 'real-token', user: OWNER });
    if (method === 'POST' && path === '/api/auth/claim-guest') {
      state.accountProjects = [...state.accountProjects, ...state.guestProjects];
      state.guestProjects = [];
      return reply({ claimed: state.accountProjects.length });
    }
    if (method === 'GET' && path === '/api/projects') {
      return reply({ projects: isAccount ? state.accountProjects : state.guestProjects });
    }
    if (method === 'GET' && path === '/api/projects/1') {
      const item = (isAccount ? state.accountProjects : state.guestProjects).find((p) => p.id === 1);
      if (!item) return reply({ error: { code: 'not_found', message: 'Project not found' } }, 404);
      return reply({ ...item, messages: [], pending_questions: [], brief: null, system: { mock_mode: true, free_only_mode: true, max_revisions: 3 } });
    }
    if (method === 'GET' && path === '/api/projects/1/history') {
      return reply({ events: state.historyEvents, executions: [] });
    }
    if (method === 'GET' && path === '/api/projects/1/blueprint') {
      return reply({
        project_id: 1,
        version: 1,
        is_final: true,
        validation_status: 'passed',
        final_validation_status: 'passed',
        versions: [{ version: 1, is_final: true, validation_status: 'passed', created_at: '2026-12-30T10:00:00Z' }],
        blueprint: { summary: 'x' },
        markdown: `# ${BLUEPRINT_NAME}\n\nUNIQUE_BLUEPRINT_BODY_TEXT`,
      });
    }
    return reply({ error: { code: 'not_found', message: 'Not found' } }, 404);
  });
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('no-account access', () => {
  let state: MockState;

  beforeEach(() => {
    localStorage.clear();
    state = { guestProjects: [], accountProjects: [], historyEvents: [], calls: [] };
    vi.stubGlobal('fetch', makeFetch(state));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('opens straight into the agent without a login wall', async () => {
    renderAt('/');
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeTruthy();
    expect(await screen.findByText('No projects yet')).toBeTruthy();
    // A guest session started automatically. Sign in and Create account are optional side buttons.
    expect(state.calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/auth/guest'))).toBe(true);
    expect(screen.queryByRole('heading', { name: 'NOVARYX' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Sign in' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Create account' })).toBeTruthy();
  });

  it('shows a signed-out blueprint in history and opens it by its name', async () => {
    state.guestProjects = [summary()];
    renderAt('/history');
    const link = await screen.findByRole('link', { name: BLUEPRINT_NAME });
    fireEvent.click(link);
    expect(await screen.findByText('UNIQUE_BLUEPRINT_BODY_TEXT')).toBeTruthy();
    // Both the project header and the rendered blueprint title show the blueprint name.
    expect(screen.getAllByRole('heading', { name: BLUEPRINT_NAME }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(BLUEPRINT_NAME).length).toBeGreaterThanOrEqual(1);
  });

  it('shows the real live step while the agents work', async () => {
    state.guestProjects = [{ ...summary(), stage: 'generating', validation_status: 'pending', has_blueprint: false }];
    state.historyEvents = [
      { id: 1, event_type: 'pipeline_started', stage: 'pipeline', data: {} },
      { id: 2, event_type: 'research_started', stage: 'research', data: {} },
    ];
    renderAt('/projects/1/conversation');
    expect(await screen.findByText('Gathering facts…')).toBeTruthy();

    // The backend sends the next real events. The label follows them, not a fake timer.
    state.historyEvents = [
      ...state.historyEvents,
      { id: 3, event_type: 'architect_started', stage: 'architect', data: { revision: 0 } },
      { id: 4, event_type: 'architect_started', stage: 'architect', data: { revision: 1 } },
    ];
    expect(await screen.findByText('Sharpening the details…', {}, { timeout: 4000 })).toBeTruthy();
  });

  it('keeps old guest blueprints after sign-in', async () => {
    state.guestProjects = [summary()];
    renderAt('/login');
    // The guest session starts first, then the optional sign-in form is shown.
    const email = await screen.findByPlaceholderText('you@example.com');
    fireEvent.change(email, { target: { value: 'owner@example.com' } });
    fireEvent.change(screen.getByPlaceholderText('Your password'), { target: { value: 'password123' } });
    const submit = screen.getAllByRole('button', { name: 'Sign in' }).find((b) => (b as HTMLButtonElement).type === 'submit')!;
    fireEvent.click(submit);

    expect(await screen.findByText(BLUEPRINT_NAME)).toBeTruthy();
    const claim = state.calls.find((c) => c.url.endsWith('/api/auth/claim-guest'));
    expect(claim).toBeTruthy();
    expect(claim!.body).toEqual({ guest_token: 'guest-token' });
    expect(claim!.auth).toBe('Bearer real-token');
    expect(screen.queryByText('Administrator access required')).toBeNull();
  });
});
