import assert from 'node:assert/strict';
import test from 'node:test';
import { renderSinglePageReport, withAuditScope } from '../app/web/static/js/demo/page-audit.js';
import { getCachedReportHtml, setCachedReportHtml } from '../app/web/static/js/demo/report-cache.js';

function singlePageFixture() {
  return {
    audit_scope: 'page',
    url: 'https://example.com/de/watch-gt6/buy/',
    requested_url: 'https://example.com/de/watch-gt6/buy/',
    final_url: 'https://example.com/de/watch-gt6/buy/',
    country: 'DE',
    target_locale: 'de',
    detected_language: 'de',
    feedback_lang: 'zh',
    page: {
      url: 'https://example.com/de/watch-gt6/buy/',
      final_url: 'https://example.com/de/watch-gt6/buy/',
      page_type: 'product',
      status_code: 200,
      response_time_ms: 186,
      title: 'WATCH GT 6 Pro kaufen',
      meta_description: 'Technische Daten und Angebote.',
      canonical: 'https://example.com/de/watch-gt6/buy/',
      html_lang: 'de-DE',
      detected_language: 'de',
      word_count: 420,
      headings: [
        { level: 'h1', text: 'WATCH GT 6 Pro' },
        { level: 'h2', text: 'Technische Daten' },
        { level: 'h3', text: 'Akku' }
      ],
      schema: { json_ld_present: true, types: ['Product', 'Offer'], has_product: true, has_offer: true },
      overall_score: 80,
      checks: [
        { key: 'title', passed: true, label: '页面标题', severity: 'issue', evidence: 'WATCH GT 6 Pro kaufen', recommendation: null },
        { key: 'canonical', passed: true, label: '规范链接', severity: 'issue', evidence: 'https://example.com/de/watch-gt6/buy/', recommendation: null },
        { key: 'h1', passed: true, label: '唯一主标题', severity: 'issue', evidence: { count: 1, texts: ['WATCH GT 6 Pro'] }, recommendation: null },
        { key: 'structured_data', passed: true, label: '结构化数据', severity: 'issue', evidence: { json_ld_present: true, types: ['Product'] }, recommendation: null },
        { key: 'image_alt', passed: false, label: '图片替代文本声明', severity: 'issue', evidence: { total: 6, missing: 2 }, recommendation: '为信息图片补充描述性 alt。' },
        { key: 'mixed_content', passed: true, label: 'HTTPS 资源安全', severity: 'issue', evidence: '0 处', recommendation: null },
        { key: 'title_length', passed: false, label: '标题长度需复核', severity: 'advisory', evidence: 'title 为 21 个字符', recommendation: '按目标语言检查标题长度。' }
      ],
      findings: [
        { key: 'image_alt', passed: false, label: '图片替代文本声明', severity: 'issue', evidence: { total: 6, missing: 2 }, recommendation: '为信息图片补充描述性 alt。' },
        { key: 'title_length', passed: false, label: '标题长度需复核', severity: 'advisory', evidence: 'title 为 21 个字符', recommendation: '按目标语言检查标题长度。' }
      ]
    },
    summary: {
      score: 80,
      scoring_version: 'single-page-checks-v2',
      passed_checks: 5,
      total_checks: 7,
      passed_required_checks: 4,
      total_required_checks: 5,
      issue_count: 1,
      advisory_count: 1,
      limitations: ['仅检查响应 HTML，不执行 JavaScript，不检查其他页面及站点级信号。']
    }
  };
}

test('withAuditScope strips site-only crawling and LLM options for page scope', () => {
  const pageReq = withAuditScope({ url: 'https://example.com/p', mode: 'premium', full_audit: true, max_pages: 50, build_knowledge_graph: true, llm: { model: 'x' } }, 'page');
  assert.equal(pageReq.audit_scope, 'page');
  assert.equal(pageReq.mode, 'standard');
  assert.equal(pageReq.full_audit, false);
  assert.equal(pageReq.max_pages, 1);
  assert.equal(pageReq.build_knowledge_graph, false);
  assert.equal('llm' in pageReq, false);
});

test('single-page report adopts the unified diagnostic-report layout with collapsed secondary panels', () => {
  const result = singlePageFixture();
  for (const lang of ['zh', 'en']) {
    const host = { innerHTML: '', className: '' };
    let cached;
    renderSinglePageReport({
      task: { url: result.url, audit_scope: 'page', result },
      host,
      lang,
      setCachedReportHtml: (_task, _lang, html) => { cached = html; }
    });
    assert.equal(host.className, 'report-shell');
    assert.equal(host.innerHTML, cached);
    const html = host.innerHTML;
    assert.match(html, /class="diagnostic-report single-page-report"/);
    assert.match(html, /data-report-version="single-page-report-v2"/);
    assert.match(html, /class="dr-overview"/);
    assert.match(html, /dr-score-value"><strong>80<\/strong>/);
    assert.match(html, /class="dr-radar"/);
    assert.match(html, /id="sp-issues"/);
    assert.match(html, /id="sp-groups"/);
    // Secondary tabs stay collapsed by default.
    for (const id of ['sp-coverage', 'sp-actions', 'sp-snapshot', 'sp-method']) {
      assert.ok(html.includes(`id="${id}">`), `${id} should be collapsed by default`);
      assert.ok(!html.includes(`id="${id}" open`), `${id} must not be open by default`);
    }
    // Issues precede advisories in the findings table.
    const issuesBlock = html.split('id="sp-issues"')[1].split('id="sp-coverage"')[0];
    assert.ok(issuesBlock.indexOf('<code>image_alt</code>') < issuesBlock.indexOf('<code>title_length</code>'));
    // Snapshot contains structured KPIs, schema tags, and heading outline.
    const snapshotBlock = html.split('id="sp-snapshot"')[1].split('id="sp-method"')[0];
    assert.match(snapshotBlock, /class="dr-snap-kpis"/);
    assert.match(snapshotBlock, /class="dr-tag">Product<\/span>/);
    assert.match(snapshotBlock, /class="sp-heading-list"/);
    assert.match(snapshotBlock, /WATCH GT 6 Pro/);
    assert.doesNotMatch(html, /NaN|undefined/);
  }
});

test('single-page report escapes unsafe HTML and rejects javascript URLs', () => {
  const xss = '<img src=x onerror=alert(1)>';
  const result = singlePageFixture();
  result.requested_url = 'javascript:alert(1)';
  result.page.title = xss;
  result.page.headings = [{ level: 'h1', text: xss }];
  result.page.findings[0].evidence = xss;
  result.page.findings[0].recommendation = xss;
  const host = { innerHTML: '', className: '' };
  renderSinglePageReport({ task: { url: 'javascript:alert(1)', audit_scope: 'page', result }, host, lang: 'zh' });
  assert.doesNotMatch(host.innerHTML, /<img |href="javascript:/);
  assert.match(host.innerHTML, /&lt;img/);
});

test('report cache discards stale single-page HTML without single-page-report-v2 marker', () => {
  const values = new Map();
  const storage = { getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, value) };
  const task = { task_id: 'single-page-123', status: 'completed', audit_scope: 'page', updated_at: '2026-12-07', result: singlePageFixture() };
  setCachedReportHtml(storage, task, 'zh', '<div class="single-page-report">legacy</div>');
  assert.equal(getCachedReportHtml(storage, task, 'zh'), null);
  const host = { innerHTML: '', className: '' };
  renderSinglePageReport({ task, host, lang: 'zh', setCachedReportHtml: (_t, _l, html) => setCachedReportHtml(storage, task, 'zh', html) });
  assert.equal(getCachedReportHtml(storage, task, 'zh'), host.innerHTML);
});
