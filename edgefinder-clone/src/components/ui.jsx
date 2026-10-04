import { Component } from 'react';
import { statusLabel } from './utils.js';

export function PageHeader({ eyebrow, title, description, action }) {
  return <div className="page-header page-header-row">
    <div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-description">{description}</p></div>
    {action}
  </div>;
}

export function Chip({ status }) { return <span className={`chip ${status || 'missing'}`}>{statusLabel(status)}</span>; }

export function Loading() { return <div className="page"><div className="loading"><div /><div /><div /></div></div>; }

export class ErrorBoundary extends Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) { console.error('Render error:', error, info?.componentStack); }
  render() {
    if (!this.state.error) return this.props.children;
    return <div className="page">
      <div className="notice" role="alert">
        <strong>Something went wrong while rendering this page.</strong>
        <span>{String(this.state.error && this.state.error.message || this.state.error)}</span>
        <button className="btn primary" style={{ marginTop: 10 }} onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    </div>;
  }
}

export function ReportMissing({ text }) {
  return <div className="report-missing">{text}</div>;
}
