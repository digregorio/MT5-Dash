// Error text for failed API calls. A bare 502/503/504 from the Vite proxy
// (backend unreachable) has no `detail` body; it must not look like a real
// application error, so it gets its own message with the HTTP status.
export function apiErrorMessage(status, body) {
  const detail = body?.detail;
  const text = typeof detail === 'string'
    ? detail
    : detail?.message || detail?.error || (Array.isArray(detail?.errors) ? detail.errors.join(' ') : null);
  if (text) return text;
  // 502 from the Vite proxy = backend momentarily unreachable (e.g. the
  // watchdog is restarting a zombie API, ~40 s); say so instead of a bare error.
  if (status === 502) return 'API reiniciando, reconectando…';
  if (status === 503 || status === 504) return `API indisponível (HTTP ${status})`;
  return `Falha na API (HTTP ${status})`;
}
