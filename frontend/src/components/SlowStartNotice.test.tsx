import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import SlowStartNotice, { SLOW_START_DELAY_MS, SLOW_START_MESSAGE } from './SlowStartNotice';

function fire(name: string) {
  act(() => {
    window.dispatchEvent(new Event(name));
  });
}

describe('slow-start note', () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('shows the waking message after 10 seconds of a pending request and hides it when the request answers', () => {
    vi.useFakeTimers();
    render(<SlowStartNotice />);

    // Real request starts, health probe fails, server waking starts.
    fire('novaryx:request-start');
    fire('novaryx:waking');

    act(() => {
      vi.advanceTimersByTime(SLOW_START_DELAY_MS - 1);
    });
    expect(screen.queryByText(SLOW_START_MESSAGE)).toBeNull();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByRole('status').textContent).toContain(SLOW_START_MESSAGE);

    // Server answered, but the waiting request is still unanswered: keep the note.
    fire('novaryx:awake');
    expect(screen.getByRole('status').textContent).toContain(SLOW_START_MESSAGE);

    // Request answers: hide the note.
    fire('novaryx:request-end');
    expect(screen.queryByText(SLOW_START_MESSAGE)).toBeNull();
  });

  it('does not show the note for a fast request even while the server wakes', () => {
    vi.useFakeTimers();
    render(<SlowStartNotice />);
    fire('novaryx:request-start');
    fire('novaryx:waking');
    act(() => {
      vi.advanceTimersByTime(4000);
    });
    fire('novaryx:awake');
    fire('novaryx:request-end');
    act(() => {
      vi.advanceTimersByTime(20000);
    });
    expect(screen.queryByText(SLOW_START_MESSAGE)).toBeNull();
  });
});
