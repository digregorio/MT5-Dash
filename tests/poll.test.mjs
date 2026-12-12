import test from 'node:test';
import assert from 'node:assert/strict';
import { createPoller } from '../src/poll.js';

// Manual timer queue: deterministic scheduler for the poller engine.
function fakeTimers() {
  let now = 0;
  let seq = 0;
  const pending = new Map();
  const schedule = (fn, ms) => {
    const id = ++seq;
    pending.set(id, { at: now + ms, fn });
    return id;
  };
  const cancel = id => pending.delete(id);
  const advance = async ms => {
    const target = now + ms;
    for (;;) {
      await Promise.resolve();
      await Promise.resolve();
      let next = null;
      for (const [id, t] of pending) {
        if (t.at <= target && (!next || t.at < next.t.at)) next = { id, t };
      }
      if (!next) break;
      pending.delete(next.id);
      now = next.t.at;
      next.t.fn();
    }
    now = target;
    await Promise.resolve();
    await Promise.resolve();
  };
  return { schedule, cancel, advance, now: () => now };
}

test('no overlap: a slow task is never started twice', async () => {
  const timers = fakeTimers();
  let calls = 0;
  let release;
  const task = () => { calls++; return new Promise(r => { release = r; }); };
  const poller = createPoller(task, {
    intervalMs: 1000, timeoutMs: 60000, pauseHidden: false,
    schedule: timers.schedule, cancel: timers.cancel,
  });
  poller.start();
  await timers.advance(10000);
  assert.equal(calls, 1);
  release('ok');
  await timers.advance(1000);
  assert.equal(calls, 2);
  poller.stop();
});

test('backoff grows on failure and resets on success', async () => {
  const timers = fakeTimers();
  const starts = [];
  let fail = true;
  const task = async () => { starts.push(timers.now()); if (fail) throw new Error('down'); return 'ok'; };
  const errors = [];
  const poller = createPoller(task, {
    intervalMs: 1000, timeoutMs: 60000, pauseHidden: false,
    onError: e => errors.push(e.message),
    schedule: timers.schedule, cancel: timers.cancel,
  });
  poller.start();
  await timers.advance(0);      // t=0 fail -> retry in 2000 (x2)
  await timers.advance(2000);   // t=2000 fail -> retry in 4000
  await timers.advance(4000);   // t=6000 fail
  assert.deepEqual(starts, [0, 2000, 6000]);
  assert.deepEqual(errors, ['down', 'down', 'down']);
  fail = false;
  await timers.advance(6000);   // t=12000 ok (backoff capped at 6x: 6000+6000) -> next in 1000
  await timers.advance(1000);   // t=13000
  assert.deepEqual(starts.slice(3), [12000, 13000]);
  poller.stop();
});

test('a timeout abort surfaces via onError instead of failing silently', async () => {
  const timers = fakeTimers();
  const errors = [];
  const task = signal => new Promise((_, reject) => {
    signal.addEventListener('abort', () => {
      const e = new Error('The operation was aborted');
      e.name = 'AbortError';
      reject(e);
    });
  });
  const poller = createPoller(task, {
    intervalMs: 1000, timeoutMs: 5000, pauseHidden: false,
    onError: e => errors.push(e),
    schedule: timers.schedule, cancel: timers.cancel,
  });
  poller.start();
  await timers.advance(5000);
  assert.equal(errors.length, 1);
  assert.equal(errors[0].name, 'TimeoutError');
  assert.match(errors[0].message, /timeout/);
  poller.stop();
});

test('hidden tab pauses polling until kicked visible', async () => {
  const timers = fakeTimers();
  let hidden = true;
  let calls = 0;
  const poller = createPoller(async () => { calls++; }, {
    intervalMs: 1000, timeoutMs: 60000, pauseHidden: true,
    isHidden: () => hidden,
    schedule: timers.schedule, cancel: timers.cancel,
  });
  poller.start();
  await timers.advance(10000);
  assert.equal(calls, 0);
  hidden = false;
  poller.kick();
  await timers.advance(0);
  assert.equal(calls, 1);
  poller.stop();
  await timers.advance(5000);
  assert.equal(calls, 1);
});
