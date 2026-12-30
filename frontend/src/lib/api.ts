const TOKEN_KEY = 'novaryx_token';
const API_BASE = (((import.meta as any).env?.VITE_API_BASE_URL as string) || '').replace(/\/+$/, '');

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

type Options = { method?: string; body?: unknown; timeoutMs?: number };

export async function api<T = any>(path: string, options: Options = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api${path}`, {
      method: options.method || (options.body !== undefined ? 'POST' : 'GET'),
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ApiError('Network error: the server could not be reached.', 0, 'network_error');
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
    if (res.status === 401 && !path.startsWith('/auth/')) {
      setToken(null);
      window.dispatchEvent(new Event('novaryx:unauthorized'));
    }
    const err = data?.error;
    throw new ApiError(err?.message || `Request failed (${res.status})`, res.status, err?.code || 'request_failed', err?.details);
  }
  return data as T;
}

export async function downloadExport(projectId: number, kind: string, fallbackName: string) {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/export/${kind}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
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
