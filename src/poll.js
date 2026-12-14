// Overlap-safe polling engine (Phase 5 / T5.2), framework-free so it can be
// unit-tested with fake timers. Chained setTimeout (not setInterval) means a
// slow task is never started twice; each run gets an AbortSignal timeout;
// failures back off exponentially (capped at 6x); a hidden tab pauses.
export function createPoller(task, {
  intervalMs = 5000,
  timeoutMs = 8000,
  pauseHidden = true,
  onOk = null,
  onError = null,
  schedule = (fn, ms) => setTimeout(fn, ms),
  cancel = id => clearTimeout(id),
  isHidden = () => typeof document !== 'undefined' && document.hidden,
} = {}) {
  let stopped = true;
  let inFlight = false;
  let timer = null;
  let failures = 0;
  let controller = null;

  const clearTimer = () => {
    if (timer !== null) { cancel(timer); timer = null; }
  };
  const scheduleNext = (delay) => {
    if (stopped) return;
    clearTimer();
    timer = schedule(run, delay);
  };

  async function run() {
    if (stopped) return;
    if (inFlight) return;
    if (pauseHidden && isHidden()) { scheduleNext(intervalMs); return; }
    inFlight = true;
    controller = new AbortController();
    let timedOut = false;
    const abortTimer = schedule(() => { timedOut = true; controller.abort(); }, timeoutMs);
    try {
      const result = await task(controller.signal);
      failures = 0;
      if (!stopped) onOk?.(result);
    } catch (e) {
      failures += 1;
      if (!stopped && timedOut) {
        // Our own deadline fired: surface it (a stop()-abort stays silent).
        const timeoutError = new Error(`poll timeout after ${timeoutMs}ms`);
        timeoutError.name = 'TimeoutError';
        onError?.(timeoutError);
      } else if (!stopped && e?.name !== 'AbortError') {
        onError?.(e);
      }
    } finally {
      cancel(abortTimer);
      inFlight = false;
      controller = null;
      if (!stopped) scheduleNext(intervalMs * Math.min(2 ** failures, 6));
    }
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      run();
    },
    stop() {
      stopped = true;
      clearTimer();
      controller?.abort();
    },
    kick() {
      if (stopped || inFlight) return;
      clearTimer();
      run();
    },
  };
}
