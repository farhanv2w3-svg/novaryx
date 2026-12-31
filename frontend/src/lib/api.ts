const TOKEN_KEY = 'novaryx_token';

type ViteEnv = { VITE_API_BASE_URL?: string; PROD?: boolean; DEV?: boolean };
const buildEnv: ViteEnv = ((import.meta as any).env || {}) as ViteEnv;

// The deployed API lives on Render. A production build uses VITE_API_BASE_URL when it is
// set at build time, and falls back to the live backend so a missing env var cannot break
// the deployed site. Local dev keeps an empty base and uses the Vite proxy (/api).
const LIVE_BACKEND = 'https://novaryx.onrender.com';
const configuredBase = (buildEnv.VITE_API_BASE_URL || '').trim();
export const API_BASE = (configuredBase || (buildEnv.PROD ? LIVE_BACKEND : '')).replace(/\/+$/, '');
const IS_REMOTE = /^https?:\/\//i.test(API_BASE) && !/^https?:\/\/(localhost|127\.0\.0\.1)(:|\/|$)/i.test(API_BASE);

// Render free instances sleep after ~15 minutes idle and need ~50-60 seconds to wake.
// Use a long timeout and one wake-and-retry instead of showing a raw network error.
export const REQUEST_TIMEOUT_MS = 120_000;
const WAKE_TIMEOUT_MS = 100_000;

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(message: string, status: number, code: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

let serverAwake = false;
let lastServerOkAt = 0;
let wakePromise: Promise<boolean> | null = null;
// Health paths are cheap. Re-check after 4 minutes idle so a sleeping server is found
// before the real request starts, instead of waiting for a raw network failure.
const HEALTH_PROBE_TIMEOUT_MS = 6000;
const REQUEST_FRESH_MS = 4 * 60_000;

function markServerOk() {
  serverAwake = true;
  lastServerOkAt = Date.now();
}

function emit(name: string) {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(name));
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function rawFetch(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function probeHealth(timeoutMs: number): Promise<boolean> {
  try {
    const res = await rawFetch(`${API_BASE}/api/health`, { method: 'GET', cache: 'no-store' }, timeoutMs);
    if (!res.ok) return false;
    const data = await res.json().catch(() => null);
    return !!data && data.status === 'ok';
  } catch {
    return false;
  }
}

/** Wait until the remote backend answers its health path. Emits waking/awake events. */
export async function ensureServerAwake(): Promise<boolean> {
  if (!IS_REMOTE) {
    serverAwake = true;
    return true;
  }
  if (serverAwake) return true;
  if (!wakePromise) {
    emit('novaryx:waking');
    wakePromise = (async () => {
      const deadline = Date.now() + WAKE_TIMEOUT_MS;
      while (Date.now() < deadline) {
        const ok = await probeHealth(Math.max(1000, deadline - Date.now()));
        if (ok) {
          markServerOk();
          emit('novaryx:awake');
          return true;
        }
        if (Date.now() >= deadline) break;
        await sleep(2000);
      }
      emit('novaryx:wake-timeout');
      return false;
    })().finally(() => {
      wakePromise = null;
    });
  }
  return wakePromise;
}

class WakeTimeoutError extends Error {}

async function prepareRequest(): Promise<void> {
  if (!IS_REMOTE) return;
  if (serverAwake && Date.now() - lastServerOkAt < REQUEST_FRESH_MS) return;
  serverAwake = false;
  // Quick health probe first. If the server is awake this ends in a fraction of a second
  // with no waking overlay. If it is asleep, show the waking state and wait for health.
  if (await probeHealth(HEALTH_PROBE_TIMEOUT_MS)) {
    markServerOk();
    return;
  }
  const ok = await ensureServerAwake();
  if (!ok) throw new WakeTimeoutError();
}

async function fetchWithWake(url: string, init: RequestInit, timeoutMs: number = REQUEST_TIMEOUT_MS): Promise<Response> {
  // Tell the screen that a real request is in flight. The slow-start note stays until it answers.
  emit('novaryx:request-start');
  try {
    return await fetchWithWakeInner(url, init, timeoutMs);
  } finally {
    emit('novaryx:request-end');
  }
}

async function fetchWithWakeInner(url: string, init: RequestInit, timeoutMs: number = REQUEST_TIMEOUT_MS): Promise<Response> {
  const run = () => rawFetch(url, init, timeoutMs);
  try {
    await prepareRequest();
  } catch {
    throw new WakeTimeoutError();
  }
  let res: Response;
  try {
    res = await run();
  } catch {
    if (!IS_REMOTE) throw new WakeTimeoutError();
    // Network error or timeout: the free server may be asleep. Wake it, then retry once.
    serverAwake = false;
    const ok = await ensureServerAwake();
    if (!ok) throw new WakeTimeoutError();
    const retry = await run();
    if (retry.ok) markServerOk();
    return retry;
  }
  // Render returns a bare 502/503/504 page while the instance starts. A JSON error from
  // our own API is a real application error and must not be retried.
  if (IS_REMOTE && [502, 503, 504].includes(res.status)) {
    const data = await res.clone().json().catch(() => null);
    if (!data || !(data as any).error) {
      serverAwake = false;
      const ok = await ensureServerAwake();
      if (ok) {
        const retry = await run();
        if (retry.ok) markServerOk();
        return retry;
      }
      throw new WakeTimeoutError();
    }
  }
  if (res.ok || res.status < 500) markServerOk();
  return res;
}

type Options = { method?: string; body?: unknown; timeoutMs?: number };

export async function api<T = any>(path: string, options: Options = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetchWithWake(
      `${API_BASE}/api${path}`,
      {
        method: options.method || (options.body !== undefined ? 'POST' : 'GET'),
        headers,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      },
      options.timeoutMs || REQUEST_TIMEOUT_MS,
    );
  } catch {
    throw new ApiError('The server is still waking up. It can take up to 60 seconds. Please try again in a moment.', 0, 'server_waking');
  }
  const text = await res.text();
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    // Only react when the failing request used the current token. A late 401 from an old
    // guest session must not remove the token of a fresh sign-in.
    if (res.status === 401 && !path.startsWith('/auth/') && getToken() === token) {
      setToken(null);
      window.dispatchEvent(new Event('novaryx:unauthorized'));
    }
    const err = data?.error;
    if (IS_REMOTE && !err && [502, 503, 504].includes(res.status)) {
      throw new ApiError('The server is still waking up. It can take up to 60 seconds. Please try again in a moment.', 0, 'server_waking');
    }
    throw new ApiError(err?.message || `Request failed (${res.status})`, res.status, err?.code || 'request_failed', err?.details);
  }
  if (!data && IS_REMOTE) {
    // The site answered with HTML instead of JSON, which means the API base is wrong.
    throw new ApiError('The API did not return JSON. Check the frontend API base URL.', 0, 'bad_api_base');
  }
  return data as T;
}

export async function downloadExport(projectId: number, kind: string, fallbackName: string) {
  const token = getToken();
  let res: Response;
  try {
    res = await fetchWithWake(`${API_BASE}/api/projects/${projectId}/export/${kind}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
  } catch {
    throw new ApiError('The server is still waking up. It can take up to 60 seconds. Please try again in a moment.', 0, 'server_waking');
  }
  if (!res.ok) {
    let msg = `Export failed (${res.status})`;
    try {
      const data = await res.json();
      msg = data?.error?.message || msg;
    } catch {
      /* ignore */
    }
    throw new ApiError(msg, res.status, 'export_failed');
  }
  const blob = await res.blob();
  const cd = res.headers.get('content-disposition') || '';
  const match = /filename="([^"]+)"/.exec(cd);
  const name = match ? match[1] : fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function fmtDate(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value.endsWith('Z') || value.includes('+') ? value : value + 'Z');
  if (isNaN(d.getTime())) return value;
  return d.toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function fmtNumber(value?: number | null): string {
  if (value === null || value === undefined) return 'unknown';
  return value.toLocaleString();
}

export const STATUS_LABELS: Record<string, string> = {
  not_started: 'Not started',
  in_progress: 'In progress',
  blocked: 'Blocked',
  completed: 'Completed',
  needs_review: 'Needs review',
};

export const CLASS_LABELS: Record<number, string> = {
  1: 'Human-required',
  2: 'AI-assisted',
  3: 'Suitable for automation',
  4: 'Human approval required',
};

export const DOMAIN_LABELS: Record<string, string> = {
  A: 'Personal AI & productivity',
  B: 'Business & commercial',
  C: 'Management & organizational',
  D: 'Agentic AI systems',
  E: 'Software products & apps',
};
