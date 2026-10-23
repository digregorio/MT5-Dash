/* Render the reference sidebar and report its tree, so a test can compare the
 * clone's menu against the captured EdgeFinder dashboard instead of trusting
 * the source file to describe itself.
 *
 * Usage: node scripts/render_report_sidebar.mjs [page]
 *   page defaults to "nfp" (a page nested three levels deep).
 */
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const page = process.argv[2] || 'nfp';

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const { NAV_TREE, ReportSidebar } = await server.ssrLoadModule('/src/components/Sidebar.jsx');
  const html = renderToStaticMarkup(React.createElement(ReportSidebar, { page, navigate: () => {} }));
  const tree = NAV_TREE.map(entry => entry.key
    ? { kind: 'item', label: entry.label, key: entry.key, depth: 0 }
    : {
      kind: 'group',
      label: entry.label,
      depth: 0,
      children: entry.children.map(child => Array.isArray(child)
        ? { kind: 'item', label: child[0], key: child[1] || null, depth: 1 }
        : {
          kind: 'group',
          label: child.label,
          depth: 1,
          children: child.children.map(item => ({ kind: 'item', label: item[0], key: item[1] || null, depth: 2 })),
        }),
    });
  console.log(JSON.stringify({
    page,
    tree,
    activeLabel: (html.match(/aria-current="page"[^>]*>([^<]+)</) || [])[1] || null,
    nestedSections: (html.match(/class="report-nav-group nested"/g) || []).length,
    nestedItems: (html.match(/report-nav-item child nested/g) || []).length,
    html,
  }));
} finally {
  await server.close();
}
