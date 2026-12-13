import type { ThreadManager } from '~/threads/thread-manager';
import type { LaceEvent, LaceEventType } from '~/threads/types';

const POLL_INTERVAL_MS = 10;

function pollEvents<R>(
  probe: () => R | undefined,
  timeoutMs: number,
  timeoutMessage: () => string
): Promise<R> {
  return new Promise<R>((settle, fail) => {
    const startedAt = Date.now();
    const attempt = () => {
      const found = probe();
      if (found !== undefined) {
        settle(found);
      } else if (Date.now() - startedAt > timeoutMs) {
        fail(new Error(timeoutMessage()));
      } else {
        setTimeout(attempt, POLL_INTERVAL_MS);
      }
    };
    attempt();
  });
}

export function waitForEvent(threadManager: ThreadManager, threadId: string,
                             eventType: LaceEventType, timeoutMs = 5000): Promise<LaceEvent> {
  return pollEvents(
    () => threadManager.getEvents(threadId).find((e) => e.type === eventType),
    timeoutMs,
    () => `Timeout waiting for ${eventType} event after ${timeoutMs}ms`
  );
}

export function waitForEventCount(threadManager: ThreadManager, threadId: string,
                                  eventType: LaceEventType, count: number,
                                  timeoutMs = 5000): Promise<LaceEvent[]> {
  let seen = 0;
  return pollEvents(
    () => {
      const hits = threadManager.getEvents(threadId).filter((e) => e.type === eventType);
      seen = hits.length;
      return hits.length >= count ? hits : undefined;
    },
    timeoutMs,
    () => `Timeout waiting for ${count} ${eventType} events after ${timeoutMs}ms (got ${seen})`
  );
}

export function waitForEventMatch(threadManager: ThreadManager, threadId: string,
                                  predicate: (event: LaceEvent) => boolean, description: string,
                                  timeoutMs = 5000): Promise<LaceEvent> {
  return pollEvents(
    () => threadManager.getEvents(threadId).find(predicate),
    timeoutMs,
    () => `Timeout waiting for ${description} after ${timeoutMs}ms`
  );
}
