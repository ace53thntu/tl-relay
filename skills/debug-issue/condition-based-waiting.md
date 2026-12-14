# Condition-Based Waiting in Tests

**Use it when** a test waits for async work with a fixed delay such as `setTimeout`, `sleep` or `time.sleep()`. Typical signs: a suite that times out only with parallel workers, failures under load that vanish on rerun, and async completion awaited through a sleep.

**Skip it when** timing is the thing under test, such as a debounce window or a throttle interval. The fixed delay stays, and a named constant carries its reason.

A fixed delay encodes an assumption about machine speed. A CI runner under load breaks that assumption, and the test flips between pass and fail.

```dot
digraph wait_choice {
    "Fixed setTimeout or sleep in the test?" [shape=diamond];
    "Is the timing itself under test?" [shape=diamond];
    "Keep the delay; name its interval" [shape=box];
    "Poll for the condition instead" [shape=box];

    "Fixed setTimeout or sleep in the test?" -> "Is the timing itself under test?" [label="yes"];
    "Is the timing itself under test?" -> "Keep the delay; name its interval" [label="yes"];
    "Is the timing itself under test?" -> "Poll for the condition instead" [label="no"];
}
```

## Method

1. Name the condition the test is really waiting for: an event, a state, a count, a file.
2. Replace the sleep with a poll on that condition:

   This sleep guesses that the upload worker finishes inside 400 ms:

   ```typescript
   await new Promise((r) => setTimeout(r, 400));
   expect(uploads.get(jobId)?.status).toBe('stored');
   ```

   This poll waits until the worker reports the job as stored:

   ```typescript
   await waitFor(() => uploads.get(jobId)?.status === 'stored', 'upload stored');
   expect(uploads.get(jobId)?.status).toBe('stored');
   ```

   A cancellation test needed two waits. With guessed sleeps, its assertion failed at random:

   ```typescript
   const sending = agent.send(threadId, 'list the repo and read two files');
   await new Promise((r) => setTimeout(r, 300));
   agent.abort();
   await sending;
   await new Promise((r) => setTimeout(r, 50));
   expect(resultsFor(threadId)).toHaveLength(2);
   ```

   Polling for the tool calls before the abort, and for their results after it, made it hold on every run:

   ```typescript
   const sending = agent.send(threadId, 'list the repo and read two files');
   await waitForEventCount(threadManager, threadId, 'TOOL_CALL', 2);
   agent.abort();
   await sending;
   await waitForEventCount(threadManager, threadId, 'TOOL_RESULT', 2);
   expect(resultsFor(threadId)).toHaveLength(2);
   ```

3. Pick the poll shape that fits the condition:

   | Waiting for | Poll |
   |-------------|------|
   | An event arrives | `waitFor(() => bus.history().find((m) => m.type === 'DONE'), 'DONE message')` |
   | A state is reached | `waitFor(() => player.state === 'ready', 'player ready')` |
   | A count is reached | `waitFor(() => inbox.items.length >= 5, 'five items')` |
   | A file appears | `waitFor(() => fs.existsSync(reportPath), 'report written')` |
   | Several conditions hold | `waitFor(() => cart.locked && cart.total > 10, 'locked cart over 10')` |

4. Use a generic poller when the project has none:

   ```typescript
   async function waitFor<T>(condition: () => T | undefined | null | false, description: string, timeoutMs = 5000): Promise<T> {
     const began = Date.now();
     for (;;) {
       const value = condition();
       if (value) return value;
       const waited = Date.now() - began;
       if (waited > timeoutMs) throw new Error(`Timeout waiting for ${description} after ${timeoutMs}ms`);
       await new Promise((r) => setTimeout(r, 10));
     }
   }
   ```

   `condition-based-waiting-example.ts` in this directory holds event-specific versions: `waitForEvent`, `waitForEventCount` and `waitForEventMatch`.

5. Keep a fixed delay only when the test checks timing, and only after the trigger:

   ```typescript
   const HEARTBEAT_INTERVAL_MS = 100;
   const TIMER_SLACK_MS = 50;
   const TWO_HEARTBEATS_MS = 2 * HEARTBEAT_INTERVAL_MS + TIMER_SLACK_MS;

   await waitForEvent(threadManager, threadId, 'HEARTBEAT_STARTED');
   await new Promise((r) => setTimeout(r, TWO_HEARTBEATS_MS));
   expect(beats(threadId)).toBeGreaterThanOrEqual(2);
   ```

   A fixed delay you keep has three parts, as this one does:

   - a named constant for its length, built from the known interval it covers plus a named slack
   - no comment: the constant's name says why the delay exists
   - a start after the test awaits the condition that begins the timed behaviour

   The slack matters: a delay of exactly two intervals wakes the test in the same millisecond the second beat falls due, and the test can wake first.

## Rules

- The assertion needs a state, so the test waits for that state. A sleep only bets on when the state arrives.
- Poll at 10 ms intervals.

  A 1 ms interval spins the CPU for no gain:

  ```typescript
  setTimeout(check, 1);
  ```

  A 10 ms interval keeps the poll cheap:

  ```typescript
  setTimeout(check, 10);
  ```

- A poll with no upper bound can hang the suite. End each poll with an error that names what never happened.

  This loop never ends if the queue never drains:

  ```typescript
  while (!queue.drained) await tick();
  ```

  This poll fails after 3 s and names the missing state:

  ```typescript
  await waitFor(() => queue.drained, 'queue drained', 3000);
  ```

- Call the getter inside the loop. A value captured before the loop never changes.

  This poll checks a snapshot taken once, so it never sees the change:

  ```typescript
  const snapshot = store.read(); await waitFor(() => snapshot.ready, 'ready');
  ```

  This poll reads the store on every probe:

  ```typescript
  await waitFor(() => store.read().ready, 'ready');
  ```

## Recorded result

Evidence, 2025-10-03 session: no race conditions remain; the suite runs 40% faster; the pass rate rose from 60% to 100% once the team fixed 15 flaky tests in 3 files.
