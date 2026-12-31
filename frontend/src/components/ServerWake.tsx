import { useEffect, useState } from 'react';
import { ensureServerAwake } from '../lib/api';

type WakeState = 'idle' | 'waking' | 'timeout';

/**
 * Shows a clear "waking the server" overlay while the free Render backend starts.
 * It asks the backend health path on first load, so an awake server costs one small request.
 */
export default function ServerWake() {
  const [state, setState] = useState<WakeState>('idle');

  useEffect(() => {
    let showTimer: number | undefined;

    const onWaking = () => {
      // Small delay so an already-awake server does not flash the overlay.
      window.clearTimeout(showTimer);
      showTimer = window.setTimeout(() => setState('waking'), 500);
    };
    const onAwake = () => {
      window.clearTimeout(showTimer);
      setState('idle');
    };
    const onTimeout = () => {
      window.clearTimeout(showTimer);
      setState('timeout');
    };

    window.addEventListener('novaryx:waking', onWaking);
    window.addEventListener('novaryx:awake', onAwake);
    window.addEventListener('novaryx:wake-timeout', onTimeout);

    ensureServerAwake().then((ok) => {
      if (ok) onAwake();
    });

    return () => {
      window.clearTimeout(showTimer);
      window.removeEventListener('novaryx:waking', onWaking);
      window.removeEventListener('novaryx:awake', onAwake);
      window.removeEventListener('novaryx:wake-timeout', onTimeout);
    };
  }, []);

  if (state === 'idle') return null;

  if (state === 'timeout') {
    return (
      <div className="wake-overlay" role="status" aria-live="polite">
        <div className="wake-card">
          <h2>The server is taking longer than usual</h2>
          <p>The free server can take up to 60 seconds to start. It may still be waking up. Wait a moment and try again.</p>
          <button
            className="btn btn-primary"
            type="button"
            onClick={() => {
              setState('idle');
              ensureServerAwake().then((ok) => {
                if (ok) setState('idle');
              });
            }}
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="wake-overlay" role="status" aria-live="polite">
      <div className="wake-card">
        <span className="spinner" aria-hidden />
        <h2>Waking the server…</h2>
        <p>Server is waking, please wait. NOVARYX runs on a free server that sleeps when idle. First start can take up to 60 seconds.</p>
      </div>
    </div>
  );
}
