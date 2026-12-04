const VP_RUN_KEY = 'ict_vp_run_id';

export function loadVpRunId() {
  try { return window.sessionStorage.getItem(VP_RUN_KEY) || null; } catch { return null; }
}

export function saveVpRunId(runId) {
  try {
    if (runId == null || runId === '') window.sessionStorage.removeItem(VP_RUN_KEY);
    else window.sessionStorage.setItem(VP_RUN_KEY, String(runId));
  } catch { /* session storage can be unavailable in sandboxed contexts */ }
}
