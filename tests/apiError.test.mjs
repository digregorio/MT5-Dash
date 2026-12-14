import test from 'node:test';
import assert from 'node:assert/strict';
import { apiErrorMessage } from '../src/apiError.js';

test('proxy 502 without detail is distinguished from a real API error', () => {
  assert.equal(apiErrorMessage(502, {}), 'API reiniciando, reconectando…');
  assert.equal(apiErrorMessage(503, {}), 'API indisponível (HTTP 503)');
  assert.equal(apiErrorMessage(504, {}), 'API indisponível (HTTP 504)');
  assert.equal(apiErrorMessage(500, {}), 'Falha na API (HTTP 500)');
  assert.equal(apiErrorMessage(404, {}), 'Falha na API (HTTP 404)');
});

test('server detail always wins over the generic text', () => {
  assert.equal(apiErrorMessage(400, { detail: 'worker rejected' }), 'worker rejected');
  assert.equal(apiErrorMessage(502, { detail: { message: 'upstream gone' } }), 'upstream gone');
  assert.equal(apiErrorMessage(500, { detail: { errors: ['a', 'b'] } }), 'a b');
});
