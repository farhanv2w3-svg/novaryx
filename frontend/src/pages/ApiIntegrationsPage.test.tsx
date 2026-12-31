import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../App';
import { AuthProvider } from '../lib/auth';

function reply(data: any, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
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

describe('API Integrations page', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('asks anonymous guests to sign in and does not call credential endpoints', async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: any) => {
        const url = String(input);
        calls.push(url);
        if (url.endsWith('/api/auth/guest')) {
          return reply({ token: 'guest-token', user: { id: 1, email: 'guest@guest.novaryx.local', name: 'Guest', role: 'guest' } }, 201);
        }
        if (url.endsWith('/api/auth/me')) return reply({ error: { code: 'unauthorized', message: 'Authentication required' } }, 401);
        return reply({ error: { code: 'not_found', message: 'Not found' } }, 404);
      }),
    );
    renderAt('/api-integrations');
    expect(await screen.findByRole('heading', { name: 'API Integrations' })).toBeTruthy();
    expect(await screen.findByText('Sign in to manage API integrations')).toBeTruthy();
    expect(calls.some((u) => u.includes('/api/credentials'))).toBe(false);
  });

  it('shows providers, a masked saved key and personal usage for a signed-in user', async () => {
    localStorage.setItem('novaryx_token', 'real-token');
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: any) => {
        const url = String(input);
        if (url.endsWith('/api/auth/me')) return reply({ user: { id: 2, email: 'owner@example.com', name: 'Owner', role: 'user' } });
        if (url.endsWith('/api/credentials/providers')) {
          return reply({
            encryption_configured: true,
            providers: [
              {
                id: 'gemini',
                name: 'Google Gemini',
                group: 'AI',
                description: 'Gemini models for the agents.',
                requires_account_id: false,
                models: ['gemini-3.5-flash-lite', 'gemini-2.5-flash'],
                adapter: 'LiteLLM (gemini)',
                connection: {
                  provider: 'gemini',
                  connected: true,
                  status: 'connected',
                  mask: '••••••••abcd',
                  account_id: null,
                  model: 'gemini-3.5-flash-lite',
                  last_error: null,
                  last_tested_at: null,
                  updated_at: '2026-12-31T00:00:00Z',
                },
              },
              {
                id: 'tavily',
                name: 'Tavily',
                group: 'Research',
                description: 'Web search for the Research Agent.',
                requires_account_id: false,
                models: [],
                adapter: 'ResearchTools (tavily search + extract)',
                connection: null,
              },
            ],
          });
        }
        if (url.endsWith('/api/credentials/usage')) {
          return reply({
            usage: [
              {
                provider: 'gemini',
                model: 'gemini-3.5-flash-lite',
                key_source: 'personal',
                request_count: 2,
                success_count: 2,
                input_tokens: 10,
                output_tokens: 5,
                total_tokens: 15,
                last_success_at: '2026-12-31T00:00:00Z',
                connected: true,
                connection_status: 'connected',
              },
            ],
          });
        }
        return reply({ error: { code: 'not_found', message: 'Not found' } }, 404);
      }),
    );
    renderAt('/api-integrations');
    expect(await screen.findByText('Google Gemini')).toBeTruthy();
    expect(screen.getByText('Tavily')).toBeTruthy();
    expect(screen.getAllByText(/••••••••abcd/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Connected').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Personal key')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Test Connection' }).length).toBe(2);
    expect(screen.getAllByRole('button', { name: 'Save Connection' }).length).toBe(2);
  });
});
