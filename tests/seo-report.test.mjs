import assert from 'node:assert/strict';
import test from 'node:test';
import { renderSeoAuditReport } from '../app/web/static/js/demo/seo-report.js';

function render(seo = {}, lang = 'zh') {
  const host = {};
  let cached;
  renderSeoAuditReport({
    task: { url: 'https://example.com', result: { seo } }, host, lang,
    setCachedReportHtml: (_task, _lang, html) => { cached = html; }
  });
  assert.equal(host.innerHTML, cached);
  return host.innerHTML;
}

test('issues precede coverage and compact, collapsed dimensions', () => {
  const html = render({ dimensions: { technical: { label: 'Technical SEO', score: 64, issues: ['A'] } } });
  assert.ok(html.indexOf('id="diagnosis-issues"') < html.indexOf('id="diagnosis-coverage"'));
  assert.ok(html.indexOf('id="diagnosis-coverage"') < html.indexOf('id="diagnosis-dimensions"'));
  assert.match(html, /<details class="dimension-details">/);
  assert.doesNotMatch(html, /<details class="dimension-details" open/);
  assert.doesNotMatch(html, /核心问题/);
  assert.doesNotMatch(html, /30 \/ 60 \/ 90/);
  assert.match(html, /href="\/api-doc#seo-checklist"/);
});

test('historical issues sort by priority and severity without mutating source', () => {
  const issues = [
    { issue_id: 'late', priority: 'P2', severity: 'medium' },
    { issue_id: 'high', priority: 'P0', severity: 'high' },
    { issue_id: 'urgent', priority: 'P0', severity: 'critical', description: '<script>unsafe</script>' }
  ];
  const html = render({ issues_table: issues });
  assert.ok(html.indexOf('<code>urgent</code>') < html.indexOf('<code>high</code>'));
  assert.ok(html.indexOf('<code>high</code>') < html.indexOf('<code>late</code>'));
  assert.equal(issues[0].issue_id, 'late');
  assert.match(html, /&lt;script&gt;unsafe&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /P0<strong>2<\/strong>/);
});

test('issues show a concise check name above small dimension metadata', () => {
  const html = render({
    coverage_checks: [{ id: 'CHK-014', summary: '采样页存在 title 缺失或长度明显异常。' }],
    issues_table: [{ issue_id: 'P-001', category: 'On-Page SEO', priority: 'P1', description: '采样页存在 title 缺失或长度明显异常。' }]
  });
  assert.match(html, /issue-check-title">页面标题/);
  assert.match(html, /issue-meta"><span>页面 SEO<\/span><code>P-001/);
});

test('empty report renders a five-column empty state in both languages', () => {
  assert.match(render(), /colspan="5"/);
  assert.match(render({}, 'en'), /No diagnostic issues found/);
});

test('SEO reports show the stored scoring version and its dimension weight', () => {
  const dimensions = { technical: { key: 'technical', label: 'Technical SEO', score: 80, weight: 0.25 } };
  const current = render({ scoring_version: 'seo-audit-v2', dimensions });
  assert.match(current, /seo-audit-v2/);
  assert.doesNotMatch(current, /seo-audit-v1/);
  assert.match(current, /report-dim-pill">25%/);
  const historical = render({ dimensions, weighted_scores: { technical: { normalized_weight: 0.2316 } } });
  assert.match(historical, /seo-audit-v1/);
  assert.match(historical, /report-dim-pill">23.2%/);
});

test('v3 reports show the score interval, evidence coverage, base rule points and unscored advisory evidence', () => {
  const seo = {scoring_version: 'seo-audit-v3', overall_score: 74, provisional: true, evidence_coverage: 0.92,
    score_range: {score: 74, min: 70, max: 76, provisional: true, evidence_coverage: 0.92},
    dimensions: {technical: {key: 'technical', label: 'Technical SEO', score: 80, weight: .25,
      earned_points: 17.6, measured_points: 22, applicable_points: 25, evidence_coverage: 0.88}},
    rule_scores: {technical: [{key: 'render', title: '渲染对照', earned: 0, max_points: 3,
      status: 'unknown', evidence: [{url: 'https://example.com/product', value: null}]}]},
    advisories: [{key: 'keywords', title: '目标关键词相关性', status: 'needs_input'}]};
  const html = render(seo);
  assert.match(html, /证据覆盖率 <b>92%<\/b>/);
  assert.match(html, /70–76/);
  assert.match(html, /证据 88%/);
  assert.match(html, /17.6 \/ 22/);
  assert.match(html, /渲染对照/);
  assert.match(html, /0 \/ 3 基础分/);
  assert.match(html, /目标关键词相关性/);
  assert.match(html, /需提供目标词/);
});
