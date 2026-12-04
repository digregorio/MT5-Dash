import React from 'react';
import ValueProfileDiagnostic from '../ict/ValueProfileDiagnostic.jsx';
import { loadVpRunId, saveVpRunId } from '../ict/vpRunSession.js';

const onOpenIdea = ideaId => {
  window.location.hash = `#ict/${encodeURIComponent(ideaId)}`;
};

export default function ValueProfile({ health }) {
  return <ValueProfileDiagnostic health={health} initialRunId={loadVpRunId()} onOpenIdea={onOpenIdea} onRunChange={saveVpRunId} />;
}
