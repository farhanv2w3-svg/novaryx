import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { api, getToken, setToken } from './api';

export type User = { id: number; email: string; name: string; role: string };

type AuthContextValue = {
  user: User | null;
  loading: boolean;
  signedIn: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, name: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const guestPromise = useRef<Promise<void> | null>(null);

  // The app opens straight into the agent. A visitor without a token gets a temporary
  // guest session from the server, so every feature works without an account.
  const startGuest = useCallback(() => {
    if (!guestPromise.current) {
      guestPromise.current = (async () => {
        try {
          const res = await api<{ token: string; user: User }>('/auth/guest', { method: 'POST' });
          setToken(res.token);
          setUser(res.user);
        } catch {
          // The server may be waking or unreachable. Keep the app open; pages show their own state.
          setUser(null);
        } finally {
          setLoading(false);
          guestPromise.current = null;
        }
      })();
    }
    return guestPromise.current;
  }, []);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      await startGuest();
      return;
    }
    try {
      const res = await api<{ user: User }>('/auth/me');
      setUser(res.user);
      setLoading(false);
    } catch {
      // The stored token is invalid or expired. Start a fresh guest session.
      setToken(null);
      setUser(null);
      await startGuest();
    }
  }, [startGuest]);

  useEffect(() => {
    refresh();
    const onUnauthorized = () => {
      setUser(null);
      if (!getToken()) startGuest();
    };
    window.addEventListener('novaryx:unauthorized', onUnauthorized);
    return () => window.removeEventListener('novaryx:unauthorized', onUnauthorized);
  }, [refresh, startGuest]);

  const claimGuestWork = useCallback(async (guestToken: string | null) => {
    if (!guestToken) return;
    try {
      await api('/auth/claim-guest', { body: { guest_token: guestToken } });
    } catch {
      // Moving guest work is best effort. It must never block sign-in.
    }
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const guestToken = user?.role === 'guest' ? getToken() : null;
      const res = await api<{ token: string; user: User }>('/auth/login', { body: { email, password } });
      setToken(res.token);
      setUser(res.user);
      await claimGuestWork(guestToken);
    },
    [user, claimGuestWork],
  );

  const register = useCallback(
    async (email: string, password: string, name: string) => {
      const guestToken = user?.role === 'guest' ? getToken() : null;
      const res = await api<{ token: string; user: User }>('/auth/register', { body: { email, password, name } });
      setToken(res.token);
      setUser(res.user);
      await claimGuestWork(guestToken);
    },
    [user, claimGuestWork],
  );

  const logout = useCallback(async () => {
    setToken(null);
    setUser(null);
    setLoading(true);
    await startGuest();
  }, [startGuest]);

  const signedIn = !!user && user.role !== 'guest';

  return <AuthContext.Provider value={{ user, loading, signedIn, login, register, logout, refresh }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
