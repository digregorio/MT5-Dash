export const decisionLabel = decision => ({
  kept: 'Seria mantida',
  rejected: 'Seria rejeitada',
  unknown: 'Dados insuficientes',
}[decision] || 'Classificação indisponível');

export const phaseLabel = phase => ({
  preparation: 'Preparação',
  development: 'Desenvolvimento',
  between_windows: 'Entre janelas',
  holdout: 'Holdout em andamento',
  ingestion_grace: 'Tolerância de ingestão',
  complete: 'Janela encerrada',
  indeterminate: 'Indeterminada',
}[phase] || 'Fase não identificada');

export const archiveStatusLabel = status => ({
  not_collected: 'Nenhuma coleta arquivada',
  available: 'Arquivo de observações disponível',
}[status] || 'Estado do arquivo indisponível');

export const pageQuery = (afterId, limit) => new URLSearchParams({
  after_id: String(afterId),
  limit: String(limit),
}).toString();
