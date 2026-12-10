import test from 'node:test';
import assert from 'node:assert/strict';

import {
  decisionLabel,
  phaseLabel,
  pageQuery,
  archiveStatusLabel,
} from '../src/dst/shadowPresentation.js';

test('decision labels explain hypothetical outcomes without production language', () => {
  assert.equal(decisionLabel('kept'), 'Seria mantida');
  assert.equal(decisionLabel('rejected'), 'Seria rejeitada');
  assert.equal(decisionLabel('unknown'), 'Dados insuficientes');
  assert.equal(decisionLabel('unexpected'), 'Classificação indisponível');
});

test('phase labels describe the archived broker-time window', () => {
  assert.equal(phaseLabel('development'), 'Desenvolvimento');
  assert.equal(phaseLabel('ingestion_grace'), 'Tolerância de ingestão');
  assert.equal(phaseLabel('indeterminate'), 'Indeterminada');
  assert.equal(phaseLabel('unexpected'), 'Fase não identificada');
});

test('page query serializes bounded cursor inputs for the read-only endpoint', () => {
  assert.equal(pageQuery(125, 25), 'after_id=125&limit=25');
  assert.equal(pageQuery(0, 100), 'after_id=0&limit=100');
});

test('archive status does not imply that the worker is running', () => {
  assert.equal(archiveStatusLabel('not_collected'), 'Nenhuma coleta arquivada');
  assert.equal(archiveStatusLabel('available'), 'Arquivo de observações disponível');
  assert.equal(archiveStatusLabel('other'), 'Estado do arquivo indisponível');
});
