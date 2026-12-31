import { useEffect, useRef, useState } from 'react';

export const SLOW_START_DELAY_MS = 10_000;
export const SLOW_START_MESSAGE = 'Just wait a little, the server is waking up…';

/**
 * Shows a note in the user screen when the remote backend is waking from sleep and the
 * pending request has taken 10 seconds or more. The note stays until the request answers.
 */
export default function SlowStartNotice() {
  const [show, setShow] = useState(false);
  const pending = useRef(0);

  useEffect(() => {
    let timer: number | undefined;
    const clearTimer = () => {
      if (timer !== undefined) {
        window.clearTimeout(timer);
        timer = undefined;
      }
    };
    const hide = () => {
      clearTimer();
      setShow(false);
    };

    // Real request state from the API layer.
    const onRequestStart = () => {
      pending.current += 1;
    };
    const onRequestEnd = () => {
      pending.current = Math.max(0, pending.current - 1);
      if (pending.current === 0) hide();
    };
    // Real wake state from the API layer: the health probe failed, so the server is starting.
    const onWaking = () => {
      clearTimer();
      timer = window.setTimeout(() => setShow(true), SLOW_START_DELAY_MS);
    };
    const onAwake = () => {
      // The server answered. Keep the note only while the waiting request is still unanswered.
      if (pending.current === 0) hide();
      else clearTimer();
    };

    window.addEventListener('novaryx:request-start', onRequestStart);
    window.addEventListener('novaryx:request-end', onRequestEnd);
    window.addEventListener('novaryx:waking', onWaking);
    window.addEventListener('novaryx:awake', onAwake);
    window.addEventListener('novaryx:wake-timeout', onAwake);
    return () => {
      clearTimer();
      window.removeEventListener('novaryx:request-start', onRequestStart);
      window.removeEventListener('novaryx:request-end', onRequestEnd);
      window.removeEventListener('novaryx:waking', onWaking);
      window.removeEventListener('novaryx:awake', onAwake);
      window.removeEventListener('novaryx:wake-timeout', onAwake);
    };
  }, []);

  if (!show) return null;
  return (
    <div className="slow-start-notice" role="status" aria-live="polite">
      <span className="spinner" aria-hidden /> {SLOW_START_MESSAGE}
    </div>
  );
}
