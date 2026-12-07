import { escapeHtml as e, tx } from './shared.js';
import { displayNumber as n } from './diagnostic-data.js?v=20261207-ui-polish';
import {
  chip, formatHttpBadge, formatPageType,
  mountDiagnosticReport, renderRadar, renderSchemaSummaryBlock, safeLink
} from './diagnostic-report.js?v=20261207-ui-polish';

// Keep site requests unchanged except for their explicit scope. Page requests
// cannot accidentally retain site crawling, graph or premium options.
export function withAuditScope(payload, scope = 'site') {
  const body = { ...payload, audit_scope: scope === 'page' ? 'page' : 'site' };
  if (body.audit_scope === 'page') {
    Object.assign(body, { mode: 'standard', full_audit: false, max_pages: 1, build_knowledge_graph: false });
    delete body.llm;
  }
  return body;
}

const GROUP_DEFS = [
  {
    key: 'meta',
    label: ['元数据与语言', 'Metadata & language'],
    keys: new Set(['title', 'title_unique', 'title_length', 'description', 'description_unique', 'description_length', 'language', 'target_language', 'open_graph'])
  },
  {
    key: 'indexing',
    label: ['索引与规范', 'Indexing & canonical'],
    keys: new Set(['canonical', 'canonical_unique', 'canonical_http', 'canonical_fragment', 'canonical_target', 'indexable', 'hreflang_syntax', 'hreflang_duplicates'])
  },
  {
    key: 'structure',
    label: ['结构与正文', 'Structure & content'],
    keys: new Set(['h1', 'headings', 'empty_headings', 'heading_order', 'heading_duplicates', 'visible_text', 'main_content_depth'])
  },
  {
    key: 'schema',
    label: ['结构化数据', 'Structured data'],
    keys: new Set(['structured_data', 'jsonld_valid', 'product_schema', 'article_date', 'product_name', 'product_image', 'product_description', 'product_offers', 'offer_priceCurrency', 'offer_availability', 'offer_price'])
  },
  {
    key: 'media',
    label: ['媒体与可访问性', 'Media & accessibility'],
    keys: new Set(['viewport', 'viewport_device_width', 'viewport_zoom', 'image_alt', 'image_alt_empty', 'image_dimensions', 'link_names'])
  },
  {
    key: 'delivery',
    label: ['安全与加载', 'Security & delivery'],
    keys: new Set(['mixed_content', 'head_blocking_scripts', 'html_size'])
  }
];

function groupForCheck(key, lang) {
  const found = GROUP_DEFS.find(def => def.keys.has(key));
  if (found) return { key: found.key, label: tx(lang, ...found.label) };
  return { key: 'other', label: tx(lang, '其他规则', 'Other checks') };
}

function checkState(check) {
  if (check.passed) return 'pass';
  return check.severity === 'advisory' ? 'partial' : 'fail';
}

function severityLabel(severity, lang) {
  return severity === 'advisory' ? tx(lang, '优化建议', 'Advisory') : tx(lang, '明确问题', 'Issue');
}

function severityChip(severity, lang) {
  const isAdvisory = severity === 'advisory';
  return `<span class="priority-chip ${isAdvisory ? 'p1' : 'p0'}">${e(severityLabel(severity, lang))}</span>`;
}

function checkStatusChip(check, lang) {
  if (check.passed) return `<span class="dr-state dr-state-pass">${tx(lang, '通过', 'Pass')}</span>`;
  return check.severity === 'advisory'
    ? `<span class="dr-state dr-state-partial">${tx(lang, '优化建议', 'Advisory')}</span>`
    : `<span class="dr-state dr-state-fail">${tx(lang, '明确问题', 'Issue')}</span>`;
}

function scoreStatus(score, issueCount) {
  if (score == null || !Number.isFinite(Number(score))) return 'unknown';
  const val = Number(score);
  if (val >= 85 && issueCount === 0) return 'ready';
  if (val >= 70) return 'good';
  if (val >= 50) return 'fair';
  return 'needs_work';
}

function evidenceSearchText(value) {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  try { return JSON.stringify(value); } catch { return String(value); }
}

function summarizeEvidence(value, lang) {
  if (value == null || value === '') return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) {
    if (!value.length) return tx(lang, '无记录项 (0)', 'Empty list (0)');
    if (value.every(item => typeof item !== 'object' || item == null)) {
      const shown = value.slice(0, 4).join('、');
      return value.length > 4 ? `${shown} (+${value.length - 4})` : shown;
    }
    return tx(lang, `共 ${value.length} 条结构化记录`, `${value.length} structured entries`);
  }
  const entries = Object.entries(value).filter(([, v]) => v != null && v !== '');
  if (!entries.length) return '';
  if ('total' in value && 'missing' in value) {
    return tx(lang, `共 ${value.total} 项，缺失 ${value.missing} 项`, `${value.missing} of ${value.total} missing`);
  }
  if ('expected' in value || 'detected' in value) {
    return `${tx(lang, '目标', 'Expected')}: ${value.expected ?? '—'} · ${tx(lang, '识别', 'Detected')}: ${value.detected ?? '—'}`;
  }
  if ('word_count' in value) {
    return tx(lang, `正文约 ${Number(value.word_count).toLocaleString()} 词`, `~${Number(value.word_count).toLocaleString()} words`);
  }
  const scalar = entries.filter(([, v]) => typeof v !== 'object');
  if (scalar.length) {
    return scalar.slice(0, 4).map(([k, v]) => `${k}: ${v}`).join(' · ');
  }
  return tx(lang, `包含 ${entries.length} 个结构字段`, `${entries.length} structured fields`);
}

function renderEvidenceCell(value, lang) {
  if (value == null || value === '') return `<span class="dr-snap-muted">—</span>`;
  if (typeof value === 'string') {
    if (value.length <= 220) return `<p class="sp-evidence-text">${e(value)}</p>`;
    return `<p class="sp-evidence-text">${e(value.slice(0, 210))}…</p><details class="dr-inline-evidence"><summary>${tx(lang, '查看完整依据', 'View full evidence')}</summary><pre>${e(value)}</pre></details>`;
  }
  const summary = summarizeEvidence(value, lang);
  return `${summary ? `<p class="sp-evidence-text">${e(summary)}</p>` : ''}<details class="dr-inline-evidence"><summary>${tx(lang, '查看原始证据', 'View raw evidence')}</summary><pre>${e(JSON.stringify(value, null, 2))}</pre></details>`;
}

function renderHeadingOutline(headings, lang) {
  const list = Array.isArray(headings) ? headings.filter(h => h && (h.level || h.text)) : [];
  if (!list.length) {
    return `<p class="dr-snap-muted">${tx(lang, '未在 HTML 中检测到 H1–H6 标题标签。', 'No H1–H6 heading tags detected in HTML.')}</p>`;
  }
  return `<div class="sp-headings-scroll"><ul class="sp-heading-list">${list.slice(0, 60).map(item => {
    const level = String(item.level || 'h2').toLowerCase();
    const depth = Math.max(1, Math.min(6, Number(level.replace('h', '')) || 2));
    return `<li class="sp-heading-row sp-depth-${depth}"><span class="sp-heading-tag">${e(level.toUpperCase())}</span><span>${e(item.text || tx(lang, '（空标题）', '(Empty heading)'))}</span></li>`;
  }).join('')}</ul>${list.length > 60 ? `<p class="dr-snap-muted">${tx(lang, `仅展示前 60 个标题（共 ${list.length} 个）。`, `Showing first 60 of ${list.length} headings.`)}</p>` : ''}</div>`;
}

function metaRows(rows) {
  return `<dl class="dr-meta-list">${rows.map(([key, value, html = false]) => {
    const rendered = html ? value : (value == null || value === '' ? '—' : (typeof value === 'string' && /^https?:\/\//i.test(value) ? safeLink(value) : e(String(value))));
    return `<div><dt>${e(key)}</dt><dd>${rendered}</dd></div>`;
  }).join('')}</dl>`;
}

export function renderSinglePageReport({ task, host, lang = 'zh', setCachedReportHtml }) {
  const result = task?.result || {};
  const page = result.page || {};
  const summary = result.summary || {};
  const rawChecks = Array.isArray(page.checks) && page.checks.length
    ? page.checks
    : Array.isArray(page.findings) ? page.findings : [];
  const checks = rawChecks.map(item => {
    const group = groupForCheck(item.key, lang);
    return { ...item, groupKey: group.key, groupLabel: group.label, state: checkState(item) };
  });
  const findings = (Array.isArray(page.findings) && page.findings.length
    ? page.findings.map(item => {
      const group = groupForCheck(item.key, lang);
      return { ...item, groupKey: group.key, groupLabel: group.label, state: checkState(item) };
    })
    : checks.filter(check => !check.passed))
    .sort((a, b) => (a.severity === 'advisory' ? 1 : 0) - (b.severity === 'advisory' ? 1 : 0));

  const issueList = findings.filter(item => item.severity !== 'advisory');
  const adviceList = findings.filter(item => item.severity === 'advisory');
  const passedCount = summary.passed_checks ?? checks.filter(c => c.passed).length;
  const totalChecks = summary.total_checks ?? checks.length;
  const requiredPassed = summary.passed_required_checks ?? checks.filter(c => c.severity !== 'advisory' && c.passed).length;
  const requiredTotal = summary.total_required_checks ?? checks.filter(c => c.severity !== 'advisory').length;
  const score = summary.score ?? page.overall_score ?? null;
  const targetUrl = result.requested_url || page.url || task?.url || '';
  const finalUrl = result.final_url || page.final_url || targetUrl;
  const statusKey = scoreStatus(score, issueList.length);
  const pageTypeLabel = formatPageType(page.page_type, lang);
  const titleLen = page.title ? String(page.title).length : null;
  const descLen = page.meta_description ? String(page.meta_description).length : null;
  const schemaTypes = Array.isArray(page.schema?.types) ? page.schema.types : [];

  const groups = [...GROUP_DEFS, { key: 'other', label: ['其他规则', 'Other checks'] }]
    .map(def => {
      const items = checks.filter(c => c.groupKey === def.key);
      if (!items.length) return null;
      const passed = items.filter(c => c.passed).length;
      const groupIssues = items.filter(c => !c.passed && c.severity !== 'advisory').length;
      const groupAdvisories = items.filter(c => !c.passed && c.severity === 'advisory').length;
      const passRate = Math.round((passed / items.length) * 100);
      return {
        key: def.key,
        label: tx(lang, ...def.label),
        items,
        passed,
        issues: groupIssues,
        advisories: groupAdvisories,
        score: passRate,
        status: groupIssues > 0 ? 'fail' : groupAdvisories > 0 ? 'partial' : 'pass'
      };
    })
    .filter(Boolean);

  const actionItems = findings.filter(item => item.recommendation);
  const overviewCopy = tx(
    lang,
    `本次单页静态 HTML 诊断共执行 ${totalChecks} 项规则检查：已通过 ${passedCount} 项，发现 ${issueList.length} 项明确问题与 ${adviceList.length} 项优化建议。`,
    `Completed ${totalChecks} static HTML rule checks on this URL: ${passedCount} passed, ${issueList.length} issues, and ${adviceList.length} advisories.`
  );
  const limitations = Array.isArray(summary.limitations) && summary.limitations.length
    ? summary.limitations
    : [tx(lang, '仅检查上述链接的响应 HTML，不访问首页或其他页面，不执行 JavaScript。分数仅为适用必检项通过率，优化建议不计入分母。', 'Only the response HTML of this URL was checked. No homepage, other pages, or JavaScript execution. Score is the pass rate of required checks only.')];

  const nav = [
    ['sp-issues', tx(lang, '问题与建议', 'Findings')],
    ['sp-coverage', tx(lang, '完整覆盖清单', 'Checklist')],
    ...(groups.length ? [['sp-groups', tx(lang, '分组概览', 'Groups')]] : []),
    ['sp-actions', tx(lang, '优先行动', 'Priority actions')],
    ['sp-snapshot', tx(lang, '页面快照', 'Page snapshot')],
    ['sp-method', tx(lang, '诊断说明', 'Notes')]
  ];

  const issueRowsHtml = findings.map(item => {
    const searchBlob = [item.label, item.key, item.groupLabel, evidenceSearchText(item.evidence), item.recommendation].join(' ').toLowerCase();
    return `<tr data-issue-row data-dimension="${e(item.groupKey)}" data-priority="${e(item.severity || 'issue')}" data-search="${e(searchBlob)}">
      <td><strong class="issue-check-title">${e(item.label || item.key)}</strong><span class="issue-meta"><span>${e(item.groupLabel)}</span><code>${e(item.key)}</code></span></td>
      <td>${severityChip(item.severity, lang)}</td>
      <td class="audit-cell-copy">${renderEvidenceCell(item.evidence, lang)}</td>
      <td class="audit-cell-copy recommendation">${e(item.recommendation || '—')}</td>
    </tr>`;
  }).join('');

  host.className = 'report-shell';
  host.innerHTML = `<div class="diagnostic-report single-page-report" data-report-version="single-page-report-v2">
    <header class="dr-heading">
      <div>
        <h2>${tx(lang, '单页诊断报告', 'Single-page diagnostic report')}</h2>
        <p>${safeLink(targetUrl)}<span class="dr-page-type">${e(pageTypeLabel)}</span>${page.status_code != null ? formatHttpBadge(page.status_code) : ''}${page.response_time_ms != null ? `<span>${e(page.response_time_ms)} ms</span>` : ''}${task?.completed_at ? `<span>${e(task.completed_at.replace('T', ' ').slice(0, 16))} UTC</span>` : ''}</p>
      </div>
      <span class="dr-edition">${tx(lang, '单页诊断', 'Single-page audit')}<b>${totalChecks} ${tx(lang, '项规则检查', 'rule checks')}</b></span>
    </header>

    <section class="dr-overview${groups.length < 3 ? ' dr-overview-no-radar' : ''}" id="sp-overview">
      <div class="dr-score-ledger">
        <div class="dr-score-entry">
          <span>${tx(lang, '规则检查通过率', 'Rule pass rate')}</span>
          <div class="dr-score-value"><strong>${n(score)}</strong><small>/100</small></div>
          ${chip(statusKey, lang)}
          <small>${e(summary.scoring_version || 'single-page-checks-v2')}${requiredTotal ? ` · ${tx(lang, `必检 ${requiredPassed}/${requiredTotal}`, `Required ${requiredPassed}/${requiredTotal}`)}` : ''}</small>
        </div>
      </div>
      <div class="dr-overview-copy">
        <h3>${e(page.title || targetUrl || tx(lang, '单页诊断概览', 'Page diagnosis overview'))}</h3>
        <p>${e(overviewCopy)}</p>
        <div class="dr-scope-notice">${e(limitations[0])}</div>
        <div class="dr-stat-strip">
          <div><strong>${totalChecks}</strong><span>${tx(lang, '检查事项', 'Checks')}</span></div>
          <div><strong>${issueList.length}</strong><span>${tx(lang, '明确问题', 'Issues')}</span></div>
          <div><strong>${adviceList.length}</strong><span>${tx(lang, '优化建议', 'Suggestions')}</span></div>
          <div><strong>${passedCount}</strong><span>${tx(lang, '已通过', 'Passed')}</span></div>
        </div>
        <p class="dr-score-bounds">
          ${tx(lang, '页面类型', 'Page type')} <b>${e(pageTypeLabel)}</b>
          <span>${tx(lang, '识别语言', 'Detected lang')} ${e(result.detected_language || page.html_lang || '—')}</span>
          ${result.country || result.target_locale ? `<span>${tx(lang, '目标区域', 'Target')} ${e([result.country, result.target_locale].filter(Boolean).join(' / '))}</span>` : ''}
          <span>${tx(lang, '正文词数', 'Word count')} ${page.word_count == null ? '—' : e(Number(page.word_count).toLocaleString())}</span>
        </p>
      </div>
      ${groups.length >= 3 ? renderRadar(groups, lang, {
        caption: tx(lang, '分组通过率', 'Group pass rates'),
        footnote: tx(lang, '各分组通过规则占比 / 100', 'Passed rules per group / 100')
      }) : ''}
    </section>

    <nav class="dr-nav" aria-label="${tx(lang, '报告目录', 'Report sections')}">${nav.map(([id, label]) => `<a href="#${id}" data-report-nav>${label}</a>`).join('')}</nav>

    <section class="report-section issue-table-section" id="sp-issues">
      <div class="dr-section-head">
        <div>
          <h3>${tx(lang, '问题与建议清单', 'Issues and suggestions')}<span class="section-count">${findings.length}</span></h3>
          <p>${tx(lang, '优先展示明确检查问题，再列出需结合页面用途复核的优化建议。', 'Required check failures first, followed by advisories to verify against page intent.')}</p>
        </div>
        <div class="issue-priority-summary">
          <span class="issue-count"><i class="priority-dot p0"></i>${tx(lang, '明确问题', 'Issues')}<strong>${issueList.length}</strong></span>
          <span class="issue-count"><i class="priority-dot p1"></i>${tx(lang, '优化建议', 'Suggestions')}<strong>${adviceList.length}</strong></span>
        </div>
      </div>
      <div class="dr-filters">
        <label><span class="dr-sr-only">${tx(lang, '搜索问题', 'Search findings')}</span><input type="search" data-issue-search placeholder="${tx(lang, '搜索检查项、依据或建议', 'Search checks, evidence, or recommendations')}"></label>
        <label><span class="dr-sr-only">${tx(lang, '检查分组', 'Check group')}</span><select data-issue-dimension><option value="">${tx(lang, '全部分组', 'All groups')}</option>${groups.map(g => `<option value="${e(g.key)}">${e(g.label)}</option>`).join('')}</select></label>
        <label><span class="dr-sr-only">${tx(lang, '问题类型', 'Severity')}</span><select data-issue-priority><option value="">${tx(lang, '全部类型', 'All severities')}</option><option value="issue">${tx(lang, '明确问题', 'Issues')}</option><option value="advisory">${tx(lang, '优化建议', 'Suggestions')}</option></select></label>
        <span data-issue-count role="status" aria-live="polite">${findings.length} / ${findings.length}</span>
      </div>
      <div class="audit-table-wrap issue-table-wrap" tabindex="0" role="region" aria-label="${tx(lang, '单页问题与建议表，可横向滚动', 'Single-page findings table, scroll horizontally')}">
        <table class="audit-table issue-table sp-issue-table">
          <thead><tr>
            <th scope="col">${tx(lang, '检查事项', 'Check')}</th>
            <th scope="col">${tx(lang, '类型', 'Type')}</th>
            <th scope="col">${tx(lang, '检测依据', 'Evidence')}</th>
            <th scope="col">${tx(lang, '修复与优化建议', 'Recommendation')}</th>
          </tr></thead>
          <tbody>
            ${issueRowsHtml}
            <tr data-issue-empty ${findings.length ? 'hidden' : ''}><td colspan="4" class="audit-table-empty">${tx(lang, findings.length ? '没有匹配的条目，请调整筛选条件。' : '本次静态 HTML 检查未发现问题或优化建议。', findings.length ? 'No matching items. Adjust your filters.' : 'No issues or advisories found in this static HTML check.')}</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <details class="report-section collapsible-section coverage-section" id="sp-coverage">
      <summary class="dr-section-head">
        <div>
          <h3>${tx(lang, '完整覆盖清单', 'Complete check coverage')}<span class="section-count">${checks.length}</span></h3>
          <p>${tx(lang, '通过', 'Pass')} ${passedCount} · ${tx(lang, '明确问题', 'Issues')} ${issueList.length} · ${tx(lang, '优化建议', 'Suggestions')} ${adviceList.length}</p>
        </div>
        <span class="dr-summary-meta">${tx(lang, `共 ${checks.length} 项规则`, `${checks.length} rules`)}</span>
      </summary>
      ${checks.length ? `<ul class="dr-coverage-grid" aria-label="${tx(lang, '完整检查清单', 'Complete checklist')}">${checks.map(item => `<li class="dr-coverage-item" data-check-id="${e(item.key)}">
        <code>${e(item.key)}</code>${checkStatusChip(item, lang)}<strong>${e(item.label || item.key)}</strong>
      </li>`).join('')}</ul>` : `<p class="dr-empty" style="padding:20px">${tx(lang, '暂无完整规则清单数据。', 'No full checklist recorded.')}</p>`}
    </details>

    ${groups.length ? `<section class="report-section dimensions-section" id="sp-groups">
      <div class="dr-section-head">
        <div>
          <h3>${tx(lang, '分组检查概览', 'Check groups overview')}<span class="section-count">${groups.length}</span></h3>
          <p>${tx(lang, '按检查主题归类展示通过率，展开查看每组明细与建议。', 'Pass rates grouped by topic. Expand a card to review individual checks and recommendations.')}</p>
        </div>
      </div>
      <div class="dr-dimension-groups">
        <div class="report-dim-grid">${groups.map(g => `<article class="report-dim-card">
          <div class="report-dim-head"><h5 class="report-dim-name">${e(g.label)}</h5><span class="report-dim-pill">${g.passed}/${g.items.length}</span></div>
          <div class="report-dim-scoreline"><span class="score">${g.score}<small>%</small></span>${chip(g.status === 'fail' ? 'fail' : g.status === 'partial' ? 'partial' : 'pass', lang)}</div>
          <div class="dimension-meter"><span style="width:${g.score}%"></span></div>
          <p class="report-dim-note">${tx(lang, `通过 ${g.passed} 项 · 明确问题 ${g.issues} 项 · 优化建议 ${g.advisories} 项`, `${g.passed} passed · ${g.issues} issues · ${g.advisories} advisories`)}</p>
          <details class="dimension-details">
            <summary>${tx(lang, '查看组内检查明细', 'View group checks')}</summary>
            <div class="dr-dimension-detail">
              <ul class="dr-dim-checks">${g.items.map(item => `<li data-check-id="${e(item.key)}">
                <span><code>${e(item.key)}</code> ${e(item.label || item.key)}${!item.passed && item.recommendation ? `<small class="dr-rec">${e(item.recommendation)}</small>` : ''}</span>
                ${checkStatusChip(item, lang)}
              </li>`).join('')}</ul>
            </div>
          </details>
        </article>`).join('')}</div>
      </div>
    </section>` : ''}

    <details class="report-section collapsible-section dr-action-panel sp-action-panel" id="sp-actions">
      <summary class="dr-section-head">
        <div>
          <h3>${tx(lang, '优先行动', 'Priority actions')}<span class="section-count">${actionItems.length}</span></h3>
          <p>${tx(lang, '先处理明确检查问题，再按页面业务目标推进优化建议。', 'Fix required check issues first, then review advisories based on page goals.')}</p>
        </div>
      </summary>
      <ul class="sp-action-list">${actionItems.map(item => `<li>${severityChip(item.severity, lang)}<div><b>${e(item.label || item.key)}</b><p>${e(item.recommendation)}</p></div><span class="dr-engine">${e(item.groupLabel)}</span></li>`).join('') || `<li class="dr-list-empty">${tx(lang, '暂无需要优先整改的动作。', 'No priority actions needed.')}</li>`}</ul>
    </details>

    <details class="report-section collapsible-section" id="sp-snapshot">
      <summary class="dr-section-head">
        <div>
          <h3>${tx(lang, '页面快照', 'Page snapshot')}</h3>
          <p>${tx(lang, '请求元数据、核心内容、结构化数据与标题大纲。', 'Request metadata, core page content, structured data, and heading outline.')}</p>
        </div>
        <span class="dr-summary-meta">${e(summary.scoring_version || 'single-page-checks-v2')}</span>
      </summary>
      <div class="dr-snapshot-body">
        <div class="dr-snap-kpis">
          <div class="dr-snap-kpi"><span>${tx(lang, 'HTTP 状态', 'HTTP status')}</span><div>${formatHttpBadge(page.status_code)}</div></div>
          <div class="dr-snap-kpi"><span>${tx(lang, '响应耗时', 'Response time')}</span><strong>${page.response_time_ms == null ? '—' : `${e(page.response_time_ms)} ms`}</strong></div>
          <div class="dr-snap-kpi"><span>${tx(lang, '页面类型', 'Page type')}</span><strong>${e(pageTypeLabel)}</strong></div>
          <div class="dr-snap-kpi"><span>${tx(lang, '识别语言', 'Language')}</span><strong>${e(result.detected_language || page.html_lang || '—')}</strong></div>
          <div class="dr-snap-kpi"><span>${tx(lang, '正文词数', 'Word count')}</span><strong>${page.word_count == null ? '—' : e(Number(page.word_count).toLocaleString())}</strong></div>
          <div class="dr-snap-kpi"><span>${tx(lang, 'Schema 类型', 'Schema types')}</span><strong>${schemaTypes.length}</strong></div>
        </div>

        <div class="dr-snapshot-grid">
          <section class="dr-snap-card">
            <header class="dr-snap-card-head"><h4>${tx(lang, '页面与请求信息', 'Page and request info')}</h4><span>response_html</span></header>
            <div class="dr-snap-card-body">${metaRows([
              [tx(lang, '请求 URL', 'Requested URL'), targetUrl],
              [tx(lang, '最终 URL', 'Final URL'), finalUrl],
              ['HTTP', formatHttpBadge(page.status_code), true],
              [tx(lang, '响应耗时', 'Response time'), page.response_time_ms == null ? null : `${page.response_time_ms} ms`],
              [tx(lang, '页面语言 (html lang)', 'HTML lang'), page.html_lang],
              [tx(lang, '目标区域 / 语言', 'Country / Locale'), [result.country, result.target_locale].filter(Boolean).join(' / ') || null]
            ])}</div>
          </section>

          <section class="dr-snap-card">
            <header class="dr-snap-card-head"><h4>${tx(lang, '页面元数据与正文', 'Metadata and content')}</h4><span>${e(pageTypeLabel)}</span></header>
            <div class="dr-snap-card-body">
              <div class="dr-snap-prose-list">
                <div class="dr-snap-prose-item"><div><span>Title</span>${titleLen != null ? `<small>${titleLen} ${tx(lang, '字符', 'chars')}</small>` : ''}</div><p>${e(page.title || '—')}</p></div>
                <div class="dr-snap-prose-item"><div><span>${tx(lang, '页面描述', 'Meta description')}</span>${descLen != null ? `<small>${descLen} ${tx(lang, '字符', 'chars')}</small>` : ''}</div><p>${e(page.meta_description || '—')}</p></div>
              </div>
              ${metaRows([
                ['Canonical', page.canonical],
                [tx(lang, '正文词数', 'Word count'), page.word_count == null ? null : Number(page.word_count).toLocaleString()],
                [tx(lang, '标题总数', 'Headings'), Array.isArray(page.headings) ? page.headings.length : null]
              ])}
            </div>
          </section>

          <section class="dr-snap-card">
            <header class="dr-snap-card-head"><h4>${tx(lang, '结构化数据 (Schema)', 'Structured data (Schema)')}</h4><span>JSON-LD</span></header>
            <div class="dr-snap-card-body">
              ${renderSchemaSummaryBlock(page.schema, null, lang)}
            </div>
          </section>

          <section class="dr-snap-card">
            <header class="dr-snap-card-head"><h4>${tx(lang, '标题层级大纲', 'Heading outline')}</h4><span>${Array.isArray(page.headings) ? `${page.headings.length} ${tx(lang, '个标题', 'headings')}` : 'Headings'}</span></header>
            <div class="dr-snap-card-body">
              ${renderHeadingOutline(page.headings, lang)}
            </div>
          </section>
        </div>
      </div>
    </details>

    <details class="report-section collapsible-section" id="sp-method">
      <summary class="dr-section-head"><div><h3>${tx(lang, '诊断范围与计分说明', 'Scope and scoring notes')}</h3></div></summary>
      <div class="dr-method">
        ${metaRows([
          [tx(lang, '规则版本', 'Scoring version'), summary.scoring_version || 'single-page-checks-v2'],
          [tx(lang, '计分方式', 'Scoring method'), tx(lang, '适用必检项通过数 ÷ 适用必检项总数 × 100（优化建议不计入分母）', summary.score_method || 'passed_required_checks / applicable_required_checks * 100; advisory checks excluded')],
          [tx(lang, '必检通过情况', 'Required checks'), `${requiredPassed} / ${requiredTotal}`],
          [tx(lang, '规则覆盖情况', 'All checks'), `${passedCount} / ${totalChecks}`]
        ])}
        <ul>${limitations.map(note => `<li>${e(note)}</li>`).join('')}</ul>
      </div>
    </details>
  </div>`;
  mountDiagnosticReport(host);
  setCachedReportHtml?.(task, lang, host.innerHTML);
}
