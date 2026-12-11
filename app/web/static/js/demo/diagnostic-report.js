import { escapeHtml as e, tx } from './shared.js';
import {
  buildDiagnosticData, displayNumber as n, displayPercent as pct,
  geoDimensionName, sgeoDimensionName, platformPolicies, reportState
} from './diagnostic-data.js?v=20261207-ui-polish';

const cleanList = items => [...new Set((items || []).filter(Boolean))];
export const safeLink = (url, label = url) => /^https?:\/\//i.test(url || '')
  ? `<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(label)}</a>` : e(label || '—');
export const chip = (status, lang) => `<span class="dr-state dr-state-${e(status)}">${e(reportState(status, lang))}</span>`;
const priority = value => `<span class="priority-chip ${e(String(value || '').toLowerCase())}">${e(value || '—')}</span>`;
const empty = text => `<p class="dr-empty">${e(text)}</p>`;
const plain = value => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
const kv = rows => `<dl class="dr-facts">${rows.map(([key, value]) => `<div><dt>${e(key)}</dt><dd>${e(plain(value))}</dd></div>`).join('')}</dl>`;
const jsonDetails = (value, lang, label) => `<details class="dr-raw"><summary>${e(label || tx(lang, '查看原始证据', 'View raw evidence'))}</summary><pre>${e(JSON.stringify(value ?? {}, null, 2))}</pre></details>`;
const heading = (title, note = '', count = null) => `<div class="dr-section-head"><div><h3>${e(title)}${count == null ? '' : `<span class="section-count">${count}</span>`}</h3>${note ? `<p>${e(note)}</p>` : ''}</div></div>`;

const PAGE_TYPE_NAMES = {
  homepage: ['首页', 'Homepage'],
  home: ['首页', 'Homepage'],
  product: ['产品页', 'Product'],
  article: ['文章页', 'Article'],
  blog: ['博客页', 'Blog'],
  category: ['分类页', 'Category'],
  collection: ['集合页', 'Collection'],
  docs: ['文档页', 'Docs'],
  documentation: ['文档页', 'Docs'],
  faq: ['FAQ', 'FAQ'],
  about: ['关于页', 'About'],
  contact: ['联系页', 'Contact'],
  pricing: ['定价页', 'Pricing'],
  service: ['服务页', 'Service'],
  landing: ['落地页', 'Landing'],
  support: ['支持页', 'Support'],
  page: ['常规页面', 'Page']
};

export function formatPageType(type, lang = 'zh') {
  const key = String(type || 'page').toLowerCase().trim();
  const names = PAGE_TYPE_NAMES[key];
  return names ? tx(lang, ...names) : String(type || 'page');
}

export function formatHtmlSize(length, lang = 'zh') {
  if (length == null || !Number.isFinite(Number(length))) return '—';
  const num = Number(length);
  if (num >= 1024) {
    return `${(num / 1024).toFixed(1)} KB (${num.toLocaleString()} ${tx(lang, '字符', 'chars')})`;
  }
  return `${num.toLocaleString()} ${tx(lang, '字符', 'chars')}`;
}

export function formatHttpBadge(code) {
  if (code == null || code === '') return '<span class="dr-http-badge is-na">HTTP —</span>';
  const num = Number(code);
  const tone = num >= 400 ? 'is-fail' : num >= 300 ? 'is-warn' : num >= 200 ? 'is-ok' : 'is-na';
  return `<span class="dr-http-badge ${tone}">HTTP ${e(num)}</span>`;
}

export function formatBoolPill(value, lang = 'zh', labels = null) {
  if (value == null) return '<span class="dr-mini-pill is-na">—</span>';
  const yes = labels?.[0] || tx(lang, '已配置', 'Yes');
  const no = labels?.[1] || tx(lang, '未检测到', 'No');
  return value
    ? `<span class="dr-mini-pill is-yes">✓ ${e(yes)}</span>`
    : `<span class="dr-mini-pill is-no">✗ ${e(no)}</span>`;
}

function formatTimestamp(value) {
  if (!value) return '—';
  const str = String(value);
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(str) ? `${str.replace('T', ' ').slice(0, 16)} UTC` : str;
}

function formatMetaValue(value) {
  if (value == null || value === '') return '—';
  if (typeof value === 'string' && /^https?:\/\//i.test(value)) return safeLink(value);
  return e(plain(value));
}

function metaRows(rows) {
  return `<dl class="dr-meta-list">${rows.map(([key, value, html = false]) =>
    `<div><dt>${e(key)}</dt><dd>${html ? value : formatMetaValue(value)}</dd></div>`).join('')}</dl>`;
}

const SCHEMA_FLAG_LABELS = [
  ['has_organization', ['Organization', 'Organization']],
  ['has_website', ['WebSite', 'WebSite']],
  ['has_product', ['Product', 'Product']],
  ['has_offer', ['Offer', 'Offer']],
  ['has_article', ['Article', 'Article']],
  ['has_faq_page', ['FAQPage', 'FAQPage']],
  ['has_service', ['Service', 'Service']],
  ['has_local_business', ['LocalBusiness', 'LocalBusiness']],
  ['has_breadcrumb_list', ['BreadcrumbList', 'BreadcrumbList']],
  ['has_defined_term', ['DefinedTerm', 'DefinedTerm']],
  ['has_date_published', ['datePublished', 'datePublished']],
  ['has_date_modified', ['dateModified', 'dateModified']]
];

const ENTITY_SIGNAL_LABELS = [
  ['company_name_detected', ['品牌 / 企业主体', 'Company name']],
  ['same_as_detected', ['sameAs 实体关联', 'sameAs links']],
  ['email_detected', ['联系邮箱', 'Email']],
  ['phone_detected', ['联系电话', 'Phone']],
  ['address_detected', ['实体地址', 'Address']],
  ['awards_detected', ['奖项荣誉', 'Awards']],
  ['certifications_detected', ['资质认证', 'Certifications']]
];

export function renderSchemaSummaryBlock(schema, jsonLdCount, lang = 'zh') {
  if (!schema || typeof schema !== 'object') {
    return `<div class="dr-snap-subblock">${metaRows([
      ['JSON-LD', jsonLdCount != null ? `${jsonLdCount}` : formatBoolPill(false, lang), jsonLdCount == null]
    ])}</div>`;
  }
  const types = Array.isArray(schema.types) ? cleanList(schema.types) : [];
  const present = schema.json_ld_present ?? (types.length > 0 || (jsonLdCount ?? 0) > 0);
  const detectedFlags = SCHEMA_FLAG_LABELS.filter(([key]) => schema[key] === true).map(([, labels]) => tx(lang, ...labels));
  const extraMetrics = [
    ...(jsonLdCount != null ? [[tx(lang, 'JSON-LD 块数', 'JSON-LD blocks'), `${jsonLdCount}`]] : []),
    ...(schema.same_as_count != null ? [['sameAs', `${schema.same_as_count}`]] : []),
    ...(schema.visible_alignment_score != null ? [[tx(lang, '正文对齐分', 'Visible alignment'), `${n(schema.visible_alignment_score)}`]] : [])
  ];
  return `<div class="dr-snap-subblock">
    <div class="dr-snap-inline-head">
      <span>JSON-LD</span>
      ${formatBoolPill(Boolean(present), lang, [tx(lang, '已检测', 'Detected'), tx(lang, '未检测到', 'Not detected')])}
      ${extraMetrics.map(([k, v]) => `<span class="dr-snap-badge">${e(k)}: <b>${e(v)}</b></span>`).join('')}
    </div>
    ${types.length ? `<div class="dr-snap-field-label">${tx(lang, '识别到的 Schema 类型', 'Detected Schema types')} (${types.length})</div>
      <div class="dr-tag-list">${types.map(t => `<span class="dr-tag">${e(t)}</span>`).join('')}</div>`
      : detectedFlags.length ? `<div class="dr-tag-list">${detectedFlags.map(t => `<span class="dr-tag">${e(t)}</span>`).join('')}</div>`
      : `<p class="dr-snap-muted">${tx(lang, '未检测到有效的 JSON-LD 结构化类型。', 'No valid JSON-LD schema types detected.')}</p>`}
    ${jsonDetails(schema, lang, tx(lang, '查看结构化原始摘要', 'View raw schema summary'))}
  </div>`;
}

function renderEntitySignalsBlock(signals, lang = 'zh') {
  if (!signals || typeof signals !== 'object') {
    return `<p class="dr-snap-muted">${tx(lang, '暂无业务实体信号数据。', 'No business entity signals recorded.')}</p>`;
  }
  const brand = signals.detected_company_name;
  const mentions = signals.homepage_brand_mentions;
  const chips = ENTITY_SIGNAL_LABELS
    .filter(([key]) => key in signals)
    .map(([key, labels]) => `<span class="dr-signal-pill ${signals[key] ? 'is-yes' : 'is-no'}"><i>${signals[key] ? '✓' : '✗'}</i>${e(tx(lang, ...labels))}</span>`);
  return `<div class="dr-snap-subblock dr-entity-block">
    ${brand || mentions != null ? `<div class="dr-entity-headline">
      ${brand ? `<div><span>${tx(lang, '识别主体名称', 'Detected entity')}</span><strong>${e(brand)}</strong></div>` : ''}
      ${mentions != null ? `<div><span>${tx(lang, '首页品牌提及', 'Homepage mentions')}</span><strong>${e(mentions)} ${tx(lang, '次', 'times')}</strong></div>` : ''}
    </div>` : ''}
    ${chips.length ? `<div class="dr-signal-chip-grid">${chips.join('')}</div>` : ''}
    ${!chips.length && !brand && mentions == null ? jsonDetails(signals, lang, tx(lang, '查看实体原始信号', 'View raw entity signals')) : ''}
  </div>`;
}

function renderMetaMap(obj, lang, emptyText) {
  const entries = obj && typeof obj === 'object' ? Object.entries(obj).filter(([, v]) => v != null && v !== '') : [];
  if (!entries.length) return `<p class="dr-snap-muted">${e(emptyText)}</p>`;
  return `<dl class="dr-kv-compact">${entries.map(([key, value]) =>
    `<div><dt><code>${e(key)}</code></dt><dd>${formatMetaValue(value)}</dd></div>`).join('')}</dl>`;
}

export function renderRadar(dimensions, lang, { caption, footnote } = {}) {
  if (!dimensions.length) return '';
  const count = dimensions.length, cx = 160, cy = 126, radius = 80;
  const point = (index, ratio = 1) => {
    const angle = (index * 360 / count - 90) * Math.PI / 180;
    return [cx + radius * ratio * Math.cos(angle), cy + radius * ratio * Math.sin(angle)];
  };
  const points = ratio => dimensions.map((_, index) => point(index, ratio).join(',')).join(' ');
  const known = dimensions.every(d => d.score != null);
  return `<figure class="dr-radar"><figcaption>${e(caption || tx(lang, '维度概览', 'Dimension overview'))}</figcaption>
    <svg viewBox="0 0 320 252" role="img" aria-label="${e(dimensions.map(d => d.label + ': ' + n(d.score)).join('; '))}">
      ${[.25, .5, .75, 1].map(ratio => `<polygon points="${points(ratio)}" class="dr-radar-grid"/>`).join('')}
      ${dimensions.map((dimension, index) => {
        const [x, y] = point(index), [lx, ly] = point(index, 1.38);
        const label = dimension.label || '';
        const parts = /^(.*?[：:])\s*(.*)$/.exec(label);
        const shorten = text => text.length > 13 ? text.slice(0, 12) + '…' : text;
        return `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" class="dr-radar-grid"/>
          <text x="${lx}" y="${ly}" text-anchor="middle" class="dr-radar-label">${parts
            ? `<tspan x="${lx}" dy="-4">${e(parts[1])}</tspan><tspan x="${lx}" dy="13">${e(shorten(parts[2]))}</tspan>`
            : e(shorten(label))}</text>`;
      }).join('')}
      ${known ? `<polygon points="${dimensions.map((d, i) => point(i, Math.max(0, Math.min(100, d.score)) / 100).join(',')).join(' ')}" class="dr-radar-area"/>` : ''}
      ${dimensions.filter(d => d.score != null).map(d => { const [x, y] = point(dimensions.indexOf(d), Math.max(0, Math.min(100, d.score)) / 100); return `<circle cx="${x}" cy="${y}" r="3" class="dr-radar-dot"><title>${e(d.label)}: ${n(d.score)}</title></circle>`; }).join('')}
    </svg><span>${e(footnote || tx(lang, '各维度原始分 / 100', 'Raw dimension scores / 100'))}</span></figure>`;
}

function renderOverview(task, data, lang) {
  const result = task.result || {}, discovery = result.discovery || {}, geo = data.geo, seo = data.seo;
  const summary = seo && !geo ? result.summary || {} : result.seo_summary || {};
  const scores = [
    ...(data.sgeo ? [{ label: tx(lang, 'SGEO 搜索就绪度', 'SGEO search readiness'), score: data.sgeo.score, status: data.sgeo.readiness_status || data.sgeo.status, note: data.sgeo.provisional ? tx(lang, '暂定评分', 'Provisional score') : data.sgeo.scoring_version }] : []),
    ...(seo ? [{ label: tx(lang, 'SEO 健康分', 'SEO health score'), score: seo.overall_score ?? seo.score ?? summary.overall_score, status: (seo.provisional || seo.score_range?.provisional) ? 'provisional' : seo.status || summary.status, note: data.seoVersion }] : []),
    ...(geo && !data.sgeo ? [{ label: tx(lang, '站内 GEO 就绪度', 'On-site GEO readiness'), score: geo.score, status: geo.readiness_status || geo.status, note: geo.provisional ? tx(lang, '暂定评分', 'Provisional score') : geo.scoring_version }] : [])
  ];
  const title = tx(lang, data.sgeo ? '网站 SGEO 诊断报告' : seo && geo ? '历史 SEO+GEO 诊断报告' : seo ? '网站 SEO 诊断报告' : '网站 GEO 诊断报告',
    data.sgeo ? 'Website SGEO diagnostic report' : seo && geo ? 'Historical SEO + GEO report' : seo ? 'Website SEO report' : 'Website GEO report');
  const description = result.summary?.summary || tx(lang, '从已采集的页面证据中定位优化事项。', 'Find improvements grounded in the collected page evidence.');
  return `<header class="dr-heading"><div><h2>${title}</h2><p>${safeLink(task.url || discovery.final_url)}${task.completed_at ? `<span>${e(task.completed_at.replace('T', ' ').slice(0, 16))} UTC</span>` : ''}</p></div>
    <span class="dr-edition">${tx(lang, '诊断结果', 'Diagnostic results')}<b>${data.dimensions.length} ${tx(lang, '个维度', 'dimensions')}</b></span></header>
    <section class="dr-overview" id="diagnosis-overview">
      <div class="dr-score-ledger">${scores.map(score => `<div class="dr-score-entry"><span>${score.label}</span><div class="dr-score-value"><strong>${n(score.score)}</strong><small>/100</small></div>${chip(score.status, lang)}<small>${e(score.note || '')}</small></div>`).join('')}</div>
      <div class="dr-overview-copy"><h3>${e(discovery.homepage?.title || discovery.domain || task.domain || tx(lang, '站点诊断概览', 'Site diagnosis'))}</h3><p>${e(description)}</p>
        <div class="dr-scope-notice">${data.sgeo
          ? tx(lang, '从发现、抓取到理解、引用，以一套检查衡量搜索与生成式引擎的共同就绪度。', 'One rubric covers discovery, crawling, understanding and citation readiness across search and generative engines.')
          : geo && seo
          ? `SEO ${n(seo.overall_score)}/100 · GEO ${n(geo.score)}/100 — ${tx(lang, '两套独立评分，共享页面证据；分数不平均。', 'Independent SEO results and GEO readiness, sharing page evidence. Scores are not averaged.') }`
          : geo ? tx(lang, '站内就绪度不代表实际收录、AI 引用概率或事实核查结果。', 'On-site readiness does not establish indexing, AI citation probability, or factual accuracy.')
            : tx(lang, '基于采样页面的搜索健康检查，先处理阻断和高优先级问题。', 'Search health checks from sampled pages. Resolve blockers and high-priority issues first.')}</div>
        <div class="dr-stat-strip">
          <div><strong>${data.checks.length}</strong><span>${tx(lang, '检查事项', 'Checks')}</span></div>
          <div><strong>${data.issues.length}</strong><span>${tx(lang, '待整改', 'Issues')}</span></div>
          <div><strong>${data.pending.length}</strong><span>${tx(lang, '待核验事项', 'Unverified checks')}</span></div>
        </div>
        ${(() => {
          const seoCoverage = seo?.evidence_coverage ?? seo?.score_range?.evidence_coverage ?? seo?.coverage_summary?.evidence_coverage;
          if (!seo || (seoCoverage == null && !seo?.score_range?.provisional)) return '';
          const parts = [
            ...(seoCoverage != null ? [`${tx(lang, '证据覆盖率', 'Evidence coverage')} <b>${pct(seoCoverage)}</b>`] : []),
            ...(seo?.score_range?.min != null && seo?.score_range?.max != null
              ? [`<span>${tx(lang, '分数区间', 'Score bounds')} <b>${n(seo.score_range.min)}–${n(seo.score_range.max)}</b></span>`] : [])
          ];
          return parts.length ? `<p class="dr-score-bounds">${parts.join(' ')}</p>` : '';
        })()}
        ${geo ? `<p class="dr-score-bounds">${tx(lang, '证据覆盖率', 'Evidence coverage')} <b>${pct(geo.coverage?.evidence_coverage)}</b>
          <span>${tx(lang, '分数区间', 'Score bounds')} ${(geo.score_range || []).map(n).join('–') || '—'}</span>
          <span>${geo.coverage?.blocked_pages ?? 0} ${tx(lang, '个阻断页面', 'blocked pages')}</span></p>` : ''}
      </div>${renderRadar(data.dimensions.filter(d => d.engine === (data.sgeo ? 'SGEO' : geo ? 'GEO' : 'SEO')), lang)}
    </section>`;
}

function evidenceText(value) {
  if (typeof value === 'string') return value;
  if (!value) return '';
  return JSON.stringify(value);
}

function issueRows(issues, lang) {
  return issues.map(item => `<tr data-issue-row data-engine="${item.engine}" data-dimension="${e(item.dimension || '')}" data-priority="${e(item.priority || '')}" data-search="${e([item.label, item.id, item.category, item.summary, evidenceText(item.evidence), item.recommendation].join(' ').toLowerCase())}">
    <td><strong class="issue-check-title">${e(item.label)}</strong><span class="issue-meta"><span>${e(item.category || item.engine)}</span><code>${e(item.id)}</code></span><span class="dr-engine">${item.engine}</span></td>
    <td>${priority(item.priority)}${item.blocker ? `<span class="dr-blocker-label">${tx(lang, '关键阻断', 'Blocker')}</span>` : ''}</td>
    <td class="audit-cell-copy"><strong>${e(item.summary || item.label)}</strong>${item.affected_urls?.length ? `<p>${tx(lang, '影响', 'Affects')} ${item.affected_urls.length} ${tx(lang, '个采样页面', 'sampled pages')} · <a href="#diagnosis-pages" data-open-pages data-target-page="${e(item.affected_urls[0])}">${tx(lang, '查看页面证据', 'View page evidence')}</a></p>` : ''}
      ${item.evidence ? `<details class="dr-inline-evidence"><summary>${tx(lang, '查看检测证据', 'View evidence')}</summary><pre>${e(plain(item.evidence))}</pre></details>` : ''}</td>
    <td class="audit-cell-copy">${e(item.impact || '—')}</td><td class="audit-cell-copy recommendation">${e(item.recommendation || '—')}
      ${item.acceptance_criteria ? `<p><b>${tx(lang, '验收：', 'Accept: ')}</b>${e(item.acceptance_criteria)}</p>` : ''}
      ${item.owner_team || item.estimated_effort ? `<small>${e([item.owner_team, item.estimated_effort].filter(Boolean).join(' · '))}</small>` : ''}</td>
  </tr>`).join('');
}

function renderIssues(data, lang) {
  const priorities = ['P0', 'P1', 'P2', 'P3'].map(p => {
    const count = data.issues.filter(item => item.priority === p).length;
    return count ? `<span class="issue-count"><i class="priority-dot ${p.toLowerCase()}"></i>${p}<strong>${count}</strong></span>` : '';
  }).join('');
  return `<section class="report-section issue-table-section" id="diagnosis-issues">
    <div class="dr-section-head"><div><h3>${tx(lang, '问题清单', 'Diagnostic issues')}<span class="section-count">${data.issues.length}</span></h3><p>${tx(lang, '按优先级排序，逐项查看影响、检测证据与修复建议。', 'Sorted by priority, with impact, evidence, and remediation for each finding.')}</p></div><div class="issue-priority-summary">${priorities}</div></div>
    <div class="dr-filters">
      <label><span class="dr-sr-only">${tx(lang, '搜索问题', 'Search issues')}</span><input type="search" data-issue-search placeholder="${tx(lang, '搜索检查项、证据或建议', 'Search checks, evidence, or recommendations')}"></label>
      ${data.geo && data.seo ? `<label><span class="dr-sr-only">${tx(lang, '诊断类型', 'Audit type')}</span><select data-issue-engine><option value="">${tx(lang, '全部类型', 'All types')}</option><option>SEO</option><option>GEO</option></select></label>` : ''}
      ${data.sgeo ? `<label><span class="dr-sr-only">${tx(lang, '诊断维度', 'Dimension')}</span><select data-issue-dimension><option value="">${tx(lang, '全部维度', 'All dimensions')}</option>${data.dimensions.map(d => `<option value="${e(d.key)}">${e(d.label)}</option>`).join('')}</select></label>` : ''}
      <label><span class="dr-sr-only">${tx(lang, '优先级', 'Priority')}</span><select data-issue-priority><option value="">${tx(lang, '全部优先级', 'All priorities')}</option>${['P0', 'P1', 'P2', 'P3'].map(p => `<option>${p}</option>`).join('')}</select></label>
      <span data-issue-count role="status" aria-live="polite">${data.issues.length} / ${data.issues.length}</span>
    </div><div class="audit-table-wrap issue-table-wrap" tabindex="0" role="region" aria-label="${tx(lang, '诊断问题表，可横向滚动', 'Diagnostic issues, scroll horizontally')}">
      <table class="audit-table issue-table"><thead><tr>${[tx(lang, '检查事项', 'Check'), tx(lang, '优先级', 'Priority'), tx(lang, '发现的问题与证据', 'Issue and evidence'), tx(lang, '影响', 'Impact'), tx(lang, '修复建议', 'Recommendation')].map(label => `<th scope="col">${label}</th>`).join('')}</tr></thead><tbody>
      ${issueRows(data.issues, lang)}<tr data-issue-empty ${data.issues.length ? 'hidden' : ''}><td colspan="5" class="audit-table-empty">${tx(lang, data.issues.length ? '没有匹配的问题，请调整筛选条件。' : '本次诊断未发现明确问题。待核验事项仍需补充证据。', data.issues.length ? 'No matching issues. Adjust your filters.' : 'No diagnostic issues found. Unverified checks still need evidence.')}</td></tr>
      </tbody></table></div></section>`;
}

function renderCoverage(data, lang) {
  const checks = [...data.checks].sort((left, right) => String(left.id).localeCompare(String(right.id), 'en', { numeric: true }));
  return `<details class="report-section collapsible-section coverage-section" id="diagnosis-coverage">
    <summary class="dr-section-head"><div><h3>${tx(lang, '完整覆盖清单', 'Complete coverage checklist')}<span class="section-count">${data.checks.length}</span></h3>
      <p>${tx(lang, '通过', 'Pass')} ${data.counts.pass} · ${tx(lang, '待整改', 'Needs work')} ${data.counts.fail} · ${tx(lang, '部分满足', 'Partial')} ${data.counts.partial} · ${tx(lang, '待核验', 'Unverified')} ${data.counts.unknown} · ${tx(lang, '不适用', 'N/A')} ${data.counts.na}</p></div>
      <a class="checklist-doc-link" href="/api-doc#${data.sgeo ? 'sgeo-scoring' : data.geo ? 'geo-scoring' : 'seo-checklist'}" target="_blank" rel="noreferrer">${tx(lang, '检测清单说明', 'Checklist guide')}</a></summary>
    ${checks.length ? `<ul class="dr-coverage-grid" aria-label="${tx(lang, '完整检查清单', 'Complete checklist')}">${checks.map(check => `<li class="dr-coverage-item" data-check-id="${e(check.id)}">
      <code>${e(check.id)}</code>${chip(check.status, lang)}<strong>${e(check.check || check.label)}</strong>
    </li>`).join('')}</ul>` : empty(tx(lang, '此历史结果未保存检查清单，可重新诊断以补充。', 'This historical result has no checklist. Run a new audit to collect one.'))}</details>`;
}

function seoEvidence(row, lang) {
  const evidence = row.evidence || [];
  if (!evidence.length) return '';
  const urls = [...new Set(evidence.map(item => item.url).filter(Boolean))].slice(0, 3);
  return `<details class="dr-raw"><summary>${tx(lang, '查看检测证据', 'View evidence')}</summary>
    <p>${urls.map(url => safeLink(url)).join('<br>')}</p><pre>${e(JSON.stringify(evidence, null, 2))}</pre></details>`;
}

function renderSeoRules(rules, lang) {
  if (!rules?.length) return '';
  return `<ul class="dr-dim-checks">${rules.map(row => `<li><div><strong>${e(row.title)}</strong>
    <small>${row.status === 'na' ? '—' : n(row.earned)} / ${n(row.max_points)} ${tx(lang, '基础分', 'base points')}</small>
    ${seoEvidence(row, lang)}</div>${row.status === 'incomplete' ? tx(lang, '部分待核验', 'Partly verified') : chip(row.status, lang)}</li>`).join('')}</ul>`;
}

function renderAdvisories(advisories, engineName, lang) {
  if (!advisories?.length) return '';
  return `<section class="report-section">${heading(tx(lang, '辅助检查与人工复核', 'Advisory checks'), tx(lang, `以下检查仅供复核与观测，不计入 ${engineName} 总分。`, `These checks are reported separately from the ${engineName} score.`))}
    <ul class="dr-dim-checks">${advisories.map(row => `<li><div><strong>${e(row.title)}</strong><p>${e(row.note || '')}</p>${seoEvidence(row, lang)}</div>
      <span>${row.status === 'needs_input' ? tx(lang, '需提供目标词', 'Target keywords needed') : row.status === 'review' ? tx(lang, '有证据可复核', 'Evidence for review') : tx(lang, '待核验', 'Unverified')}</span></li>`).join('')}</ul></section>`;
}

function renderDimensions(data, lang) {
  const evidenceEngine = engine => engine !== 'SEO';
  return `<section class="report-section dimensions-section" id="diagnosis-dimensions">${heading(tx(lang, '维度评估', 'Scored dimensions'), data.sgeo ? tx(lang, '六个维度合计 100%；每项检查只归属一个维度，展开查看计分与改进建议。', 'Six dimensions weighted to 100%. Each check belongs to one dimension. Expand for scoring and recommendations.') : tx(lang, '展开查看权重、计分依据与建议。', 'Expand for weights, scoring evidence, and recommendations.'), data.dimensions.length)}
    <div class="dr-dimension-groups">${['SGEO', 'SEO', 'GEO'].filter(engine => data.dimensions.some(d => d.engine === engine)).map(engine => `<div>${data.sgeo ? '' : `<div class="dr-group-heading"><h4>${engine === 'SEO' ? tx(lang, 'SEO 搜索健康', 'SEO search health') : tx(lang, 'GEO 站内就绪度', 'GEO on-site readiness')}</h4><span>${engine === 'GEO' ? e(data.geo.scoring_version || tx(lang, '版本未记录', 'Version not recorded')) : e(data.seoVersion)}</span></div>`}
    <div class="report-dim-grid">${data.dimensions.filter(d => d.engine === engine).map(d => {
      const owned = data.checks.filter(check => check.engine === engine && (evidenceEngine(engine) ? check.dimension === d.key : check.category === d.label));
      const score = d.score == null ? null : Math.max(0, Math.min(100, Number(d.score)));
      const hasPoints = evidenceEngine(engine) || (engine === 'SEO' && (d.applicable_points > 0 || d.measured_points > 0));
      return `<article class="report-dim-card"><div class="report-dim-head"><h5 class="report-dim-name">${e(d.label)}</h5><span class="report-dim-pill">${pct(d.normalized_weight)}</span></div>
        <div class="report-dim-scoreline"><span class="score">${n(score)}<small>/100</small></span>${hasPoints ? `<span>${tx(lang, '证据', 'Evidence')} ${pct(d.evidence_coverage)}</span>` : chip(d.status, lang)}</div>
        <div class="dimension-meter"><span style="width:${score ?? 0}%"></span></div>
        <p class="report-dim-note">${e(d.summary || (evidenceEngine(engine) ? tx(lang, '已核验项暂算；未知项保留在分数区间中。', 'Estimated from measured checks; unknowns remain in the score bounds.') : ''))}</p>
        ${evidenceEngine(engine) && d.key === 'trust' ? `<p class="report-dim-note">${tx(lang, '可信与时效为推荐提供基础；实际推荐需独立验证。', 'Trust and freshness support recommendation readiness; actual recommendations need separate verification.')}</p>` : ''}
        <details class="dimension-details"><summary>${tx(lang, '查看计分与建议', 'Scoring and recommendations')}</summary><div class="dr-dimension-detail">
          ${kv(hasPoints ? [
            [tx(lang, '已获积分 / 已测积分', 'Earned / measured points'), n(d.earned_points) + ' / ' + n(d.measured_points)],
            [tx(lang, '适用积分', 'Applicable points'), n(d.applicable_points)],
            [tx(lang, '维度分', 'Dimension score'), tx(lang, '已获积分 ÷ 已测积分 × 100', 'Earned ÷ measured × 100')],
            ...(engine === 'SEO' && d.weighted_value != null ? [[tx(lang, '加权得分', 'Weighted contribution'), n(d.weighted_value)]] : [])
          ] : [[tx(lang, '加权得分', 'Weighted contribution'), n(d.weighted_value)]])}
          ${engine === 'SEO' ? renderSeoRules(data.seo?.rule_scores?.[d.key], lang) : ''}
          ${owned.length ? `<ul class="dr-dim-checks">${owned.map(check => `<li data-check-id="${e(check.id)}"><span>${evidenceEngine(engine) ? `<strong class="dr-diagnostic-name">${e(check.diagnostic_name)}</strong>` : `<code>${e(check.id)}</code>`} ${e(check.label)}${evidenceEngine(engine) ? `<small>${tx(lang, '规则积分', 'Rule points')} ${n(check.max_points)}</small>` : ''}</span>${chip(check.status, lang)}</li>`).join('')}</ul>` : ''}
          ${cleanList(d.issues).map(issue => `<p>${e(issue)}</p>`).join('')}
          ${cleanList(d.recommendations).map(rec => `<p class="dr-rec">${e(rec)}</p>`).join('')}
          ${evidenceEngine(engine) ? cleanList(owned.filter(check => ['fail', 'partial'].includes(check.status)).map(check => check.recommendation)).map(rec => `<p class="dr-rec">${e(rec)}</p>`).join('') : ''}
        </div></details></article>`;
    }).join('')}</div></div>`).join('')}</div></section>`;
}

function renderActions(data, result, lang) {
  const actions = data.issues.filter(item => item.recommendation);
  const fallback = cleanList((data.sgeo ? result.summary || {} : result.seo_summary || result.summary || {}).quick_wins);
  const actionCount = actions.length ? Math.min(actions.length, 6) : Math.min(fallback.length, 6);
  return `<section class="dr-actions" id="diagnosis-actions">
    <details class="report-section collapsible-section dr-action-panel" id="diagnosis-priority-actions">
      <summary class="dr-section-head"><div><h3>${tx(lang, '优先行动', 'Priority actions')}<span class="section-count">${actionCount}</span></h3><p>${tx(lang, '先解除阻断，再修复高影响问题。', 'Resolve blockers, then high-impact issues.')}</p></div></summary>
      <ul>${actions.slice(0, 6).map(item => `<li>${priority(item.priority)}<div><b>${e(item.label)}</b><p>${e(item.recommendation)}</p></div><span class="dr-engine">${item.engine}</span></li>`).join('') || fallback.slice(0, 6).map(text => `<li><p>${e(text)}</p></li>`).join('') || `<li class="dr-list-empty">${tx(lang, '暂无优先动作。', 'No quick wins.')}</li>`}</ul>
    </details>
    <details class="report-section collapsible-section dr-verification-panel" id="diagnosis-verification">
      <summary class="dr-section-head"><div><h3>${tx(lang, '待核验事项', 'Verification queue')}<span class="section-count">${data.pending.length}</span></h3><p>${tx(lang, '缺少证据的项目单独跟进，不视为通过。', 'Follow up on missing evidence; unknown checks are not passes.')}</p></div></summary>
      <ul>${data.pending.map(check => `<li><code>${e(check.id)}</code><div><b>${e(check.label)}</b><p>${e(check.recommendation || tx(lang, '补充抓取、渲染或人工核验记录。', 'Collect fetch, rendering, or manual verification evidence.'))}</p>${check.unknown_urls?.length ? `<small>${check.unknown_urls.length} ${tx(lang, '个页面待核验', 'pages unverified')}</small>` : ''}</div></li>`).join('') || `<li class="dr-list-empty">${tx(lang, '当前检查清单没有待核验项。', 'No unverified items in the current checklist.')}</li>`}</ul>
    </details>
  </section>`;
}

function renderEvidenceProfile(data, lang) {
  if (!data.geo) return '';
  const positive = data.checks.filter(check => check.engine !== 'SEO' && check.status === 'pass');
  const gaps = data.checks.filter(check => check.engine !== 'SEO' && ['fail', 'partial'].includes(check.status));
  return `<section class="report-section" id="diagnosis-profile">${heading(data.sgeo ? tx(lang, '搜索与生成式检索准备度', 'Search and generative retrieval readiness') : tx(lang, 'AI 读取准备度', 'AI reading readiness'), tx(lang, '仅展示本次页面证据，不推测 AI 对品牌的认知或引用表现。', 'Observed page evidence only; no inferred brand perception or citation performance.'))}
    <div class="dr-profile"><div class="dr-capabilities">${data.dimensions.filter(d => d.engine !== 'SEO').map(d => `<div><span>${e(d.label)}</span><div class="dr-capability-track"><i style="width:${Math.max(0, Math.min(100, d.score ?? 0))}%"></i></div><b>${n(d.score)}</b></div>`).join('')}</div>
      <div class="dr-profile-evidence"><div><h4>${tx(lang, '已确认信号', 'Confirmed signals')}</h4><div class="dr-signal-tags">${positive.map(check => `<span>${e(check.label)}</span>`).join('') || empty(tx(lang, '暂无已确认的通过项。', 'No confirmed passing checks.'))}</div></div>
      <div><h4>${tx(lang, '当前缺口', 'Observed gaps')}</h4><div class="dr-signal-tags dr-signal-gaps">${gaps.map(check => `<span>${e(check.label)}</span>`).join('') || empty(tx(lang, '已测项目未发现明确缺口。', 'No gaps in the measured checks.'))}</div></div></div>
    </div></section>`;
}

function renderPlatforms(data, lang) {
  if (!data.geo) return '';
  const policies = platformPolicies(data.geo);
  const platforms = [
    ['ChatGPT', 'OAI-SearchBot'], ['Perplexity', 'PerplexityBot'],
    ['Claude', 'Claude-SearchBot'],
    ['Google AI Overviews', 'Googlebot'], ['Google AI Mode', 'Googlebot'],
    ['Gemini', null], ['Bing Copilot', 'bingbot'],
    ...(policies.some(p => p.crawler === 'Bytespider') ? [[tx(lang, '豆包 / 头条搜索', 'Doubao / Toutiao'), 'Bytespider']] : []),
    ...(policies.some(p => p.crawler === 'Baiduspider') ? [[tx(lang, '百度 / 文心搜索', 'Baidu'), 'Baiduspider']] : []),
    ...(policies.some(p => p.crawler === 'Kimi-SearchBot') ? [['Kimi', 'Kimi-SearchBot']] : [])
  ];
  const statuses = platforms.map(([, crawler]) => {
    const policy = policies.find(p => p.crawler === crawler);
    return policy?.blocked ? 'blocked' : !policy || !policy.pages.length || policy.unknown ? 'unknown' : 'pass';
  });
  const allowedCount = statuses.filter(s => s === 'pass').length;
  const blockedCount = statuses.filter(s => s === 'blocked').length;
  const unknownCount = statuses.filter(s => s === 'unknown').length;
  return `<details class="report-section collapsible-section" id="diagnosis-platforms">
    <summary class="dr-section-head"><div><h3>${tx(lang, '平台检索与抓取', 'Platform retrieval and crawling')}<span class="section-count">${platforms.length}</span></h3>
      <p>${tx(lang, '展示采样 URL 的 robots 规则，不计入独立平台分，也不代表实际曝光。', 'Robots policies for sampled URLs, without a platform score or a claim of actual visibility.')}</p></div>
      <span class="dr-summary-meta">${tx(lang, `允许 ${allowedCount} · 阻断 ${blockedCount} · 待核验 ${unknownCount}`, `Allowed ${allowedCount} · Blocked ${blockedCount} · Unverified ${unknownCount}`)}</span></summary>
    <div class="dr-platform-grid">${platforms.map(([name, crawler], index) => {
      const policy = policies.find(p => p.crawler === crawler);
      const status = statuses[index];
      return `<article class="dr-platform"><h4>${e(name)}</h4>${chip(status, lang)}<p>${e(crawler || tx(lang, '未采集独立平台抓取证据', 'No separate platform crawl evidence'))}</p>
        ${policy ? `<dl><div><dt>${tx(lang, '规则允许', 'Allowed')}</dt><dd>${policy.allowed}</dd></div><div><dt>${tx(lang, '规则阻止', 'Blocked')}</dt><dd>${policy.blocked}</dd></div><div><dt>${tx(lang, '待核验', 'Unknown')}</dt><dd>${policy.unknown}</dd></div></dl>
          <details><summary>${tx(lang, '查看路径规则', 'View path policies')}</summary>${policy.pages.map(page => `<p>${safeLink(page.url)} ${chip(page.allowed == null ? 'unknown' : page.allowed ? 'pass' : 'blocked', lang)}</p>`).join('')}</details>`
          : `<p>${tx(lang, '需补充平台观测或官方验证数据。', 'Add platform observations or verified data.')}</p>`}</article>`;
    }).join('')}</div><p class="dr-footnote">${tx(lang, 'Google 两个搜索入口共用 Googlebot 规则；这不等同于 Gemini 应用的访问或引用验证。', 'Both Google search experiences share Googlebot policy evidence. This does not verify Gemini app access or citations.')}</p></details>`;
}

function renderPages(data, lang) {
  const preview = data.pages.slice(0, 8);
  const blockedPages = data.pages.filter(item => item.geo?.status === 'blocked' || (item.geo?.status_code ?? item.seo?.status_code) >= 400).length;
  return `<details class="report-section collapsible-section" id="diagnosis-pages">
    <summary class="dr-section-head"><div><h3>${tx(lang, '逐页诊断与证据', 'Page diagnostics and evidence')}<span class="section-count">${data.pages.length}</span></h3>
      <p>${tx(lang, '展示最多 8 个采样页面，展开查看检查状态、抓取信息和整改依据。', 'Preview up to 8 sampled pages. Expand a page for check states, fetch metadata, and remediation evidence.')}</p></div>
      <span class="dr-summary-meta">${tx(lang, `预览 ${preview.length} / ${data.pages.length} 页`, `Showing ${preview.length} of ${data.pages.length}`)}${blockedPages ? ` · ${tx(lang, `${blockedPages} 页异常`, `${blockedPages} blocked`)}` : ''}</span></summary>
    <div class="dr-page-list">${preview.map((item, index) => {
      const page = item.geo || item.seo || {}, seo = item.seo;
      const allChecks = item.geo
        ? Object.values(item.geo.dimensions || {}).flatMap(d => d.checks || [])
        : [];
      const passCount = allChecks.filter(c => c.status === 'pass').length;
      const failCount = allChecks.filter(c => c.status === 'fail' || c.status === 'partial').length;
      const unknownCount = allChecks.filter(c => c.status === 'unknown').length;
      const httpCode = page.status_code ?? seo?.status_code;
      const pageTitle = page.title || seo?.title || '';
      const hasContentSignals = Boolean(data.sgeo || seo);
      return `<details class="dr-page" id="diagnosis-page-${index}" data-page-url="${e(item.url)}">
        <summary>
          <div class="dr-page-identity">
            <div class="dr-page-title-row">
              <span class="dr-page-type">${e(formatPageType(page.page_type, lang))}</span>
              ${pageTitle ? `<span class="dr-page-headline">${e(pageTitle)}</span>` : ''}
            </div>
            <strong class="dr-page-url">${e(item.url)}</strong>
          </div>
          <div class="dr-page-scores">
            ${allChecks.length ? `<span class="dr-page-check-tally" title="${tx(lang, '通过 / 待整改 / 待核验', 'Pass / Needs work / Unverified')}"><i class="is-pass">✓ ${passCount}</i>${failCount ? `<i class="is-fail">! ${failCount}</i>` : ''}${unknownCount ? `<i class="is-unknown">? ${unknownCount}</i>` : ''}</span>` : ''}
            ${item.seo && !item.geo ? `<span>SEO HTTP ${n(seo.status_code)}</span>` : formatHttpBadge(httpCode)}
            ${item.geo ? `<span class="dr-page-score-pill">${data.sgeo ? 'SGEO' : 'GEO'} <b>${n(page.score)}</b>/100</span>${chip(page.status, lang)}` : ''}
          </div>
        </summary>
        <div class="dr-page-body">
          <div class="dr-page-toolbar">
            <div class="dr-page-toolbar-url"><span>${tx(lang, '页面地址', 'Page URL')}</span>${safeLink(item.url)}</div>
            <div class="dr-page-toolbar-pills">
              ${formatHttpBadge(httpCode)}
              ${page.response_time_ms != null ? `<span class="dr-snap-badge">${e(page.response_time_ms)} ms</span>` : ''}
              ${item.geo && page.evidence_coverage != null ? `<span class="dr-snap-badge">${tx(lang, '证据覆盖', 'Coverage')} <b>${pct(page.evidence_coverage)}</b></span>` : ''}
              ${page.source_truncated ? `<span class="dr-snap-badge is-warn">${tx(lang, '源码已截断', 'Source truncated')}</span>` : ''}
            </div>
          </div>
          <div class="dr-page-meta-grid${hasContentSignals ? '' : ' is-single'}">
            <section class="dr-meta-card">
              <h4>${tx(lang, '抓取与响应元数据', 'Fetch and response metadata')}</h4>
              ${metaRows([
                [tx(lang, '最终 URL', 'Final URL'), page.final_url],
                ['HTTP', formatHttpBadge(httpCode), true],
                [tx(lang, '抓取时间', 'Fetched at'), formatTimestamp(page.fetched_at)],
                [tx(lang, '响应耗时', 'Response time'), page.response_time_ms == null ? null : page.response_time_ms + ' ms'],
                ...(item.geo ? [[tx(lang, '证据覆盖率', 'Evidence coverage'), pct(page.evidence_coverage)]] : []),
                [tx(lang, '源码截断', 'Source truncated'), page.source_truncated == null ? null : page.source_truncated ? tx(lang, '是', 'Yes') : tx(lang, '否', 'No')]
              ])}
            </section>
            ${data.sgeo ? `<section class="dr-meta-card">
              <h4>${tx(lang, '页面内容与索引信号', 'Page content and indexing signals')}</h4>
              ${metaRows([
                ['Title', page.title],
                [tx(lang, '描述', 'Description'), page.meta_description],
                ['Canonical', page.canonical],
                [tx(lang, '语言', 'Language'), page.lang],
                ['H1', page.h1_count],
                [tx(lang, '正文词数', 'Word count'), page.word_count],
                [tx(lang, '图片数量', 'Image count'), page.image_count],
                ['Noindex', page.noindex_detected == null ? null : page.noindex_detected ? tx(lang, '是 (禁止索引)', 'Yes (noindex)') : tx(lang, '否', 'No')]
              ])}
            </section>` : ''}
            ${seo ? `<section class="dr-meta-card">
              <h4>${tx(lang, 'SEO 页面信号', 'SEO page signals')}</h4>
              ${metaRows([
                ...(seo.indexability?.status ? [[tx(lang, '可索引性', 'Index eligibility'),
                  ({eligible: tx(lang, '具备索引条件', 'Eligible'), blocked: tx(lang, '存在阻断', 'Blocked'),
                    na: tx(lang, '功能页，不适用', 'Utility page, N/A'), unknown: tx(lang, '待核验', 'Unverified'),
                    alternate: tx(lang, '指向其他首选网址', 'Alternative URL')})[seo.indexability.status]],
                  ...(seo.indexability.reasons?.length ? [[tx(lang, '依据', 'Evidence'), seo.indexability.reasons.join(', ')]] : []),
                  ...(seo.indexability.preferred_url ? [[tx(lang, '首选网址', 'Preferred URL'), seo.indexability.preferred_url]] : [])] : []),
                ['Title', seo.title],
                [tx(lang, '描述', 'Description'), seo.meta_description],
                ['Canonical', seo.canonical],
                ['H1', seo.h1_count],
                [tx(lang, '正文词数', 'Word count'), seo.word_count],
                [tx(lang, '图片替代文本覆盖', 'Image alt coverage'), pct(seo.alt_coverage_ratio)],
                ['Noindex', seo.noindex_detected == null ? null : seo.noindex_detected ? tx(lang, '是 (禁止索引)', 'Yes (noindex)') : tx(lang, '否', 'No')]
              ])}
            </section>` : ''}
          </div>
          ${item.geo ? `<div class="dr-page-checks">
            <div class="dr-page-checks-bar">
              <div>
                <h4>${tx(lang, '逐项检查证据', 'Check-level evidence')}</h4>
                <span>${tx(lang, `共 ${allChecks.length} 项 · 通过 ${passCount} · 问题 ${failCount} · 待核验 ${unknownCount}`, `${allChecks.length} checks · ${passCount} pass · ${failCount} issues · ${unknownCount} unverified`)}</span>
              </div>
              <div class="dr-pill-group" role="group" aria-label="${tx(lang, '筛选检查状态', 'Filter checks')}">
                <button type="button" class="dr-pill-btn active" data-page-check-filter="all" aria-pressed="true">${tx(lang, '全部', 'All')}</button>
                <button type="button" class="dr-pill-btn" data-page-check-filter="attention" aria-pressed="false">${tx(lang, '问题 / 待核验', 'Issues / Unverified')}</button>
                <button type="button" class="dr-pill-btn" data-page-check-filter="pass" aria-pressed="false">${tx(lang, '已通过', 'Passed')}</button>
              </div>
            </div>
            ${Object.entries(item.geo.dimensions || {}).map(([key, d]) => {
              const checks = d.checks || [];
              const dimPass = checks.filter(c => c.status === 'pass').length;
              const dimIssues = checks.filter(c => ['fail', 'partial'].includes(c.status)).length;
              return `<section class="dr-page-dim-group" data-page-dim>
                <header class="dr-page-dim-head">
                  <h5>${e((data.sgeo ? sgeoDimensionName : geoDimensionName)(d.key || key, d.label, lang))}</h5>
                  <div>
                    ${d.score != null ? `<span class="dr-snap-badge">${n(d.score)}/100</span>` : ''}
                    <span class="dr-snap-badge${dimIssues ? ' is-warn' : ''}">${dimPass}/${checks.length} ${tx(lang, '通过', 'pass')}</span>
                  </div>
                </header>
                <div class="dr-page-check-grid">${checks.map(check => `<article class="dr-check-card dr-check-status-${e(check.status)}" data-check-status="${e(check.status)}">
                  <div class="dr-check-card-head"><code>${e(check.id)}</code><span class="dr-check-card-badges">${check.blocker ? priority('P0') : ''}${chip(check.status, lang)}</span></div>
                  <b>${e(check.label)}</b>
                  ${['fail', 'partial', 'unknown'].includes(check.status) && check.recommendation ? `<p class="dr-check-rec">${e(check.recommendation)}</p>` : ''}
                  ${check.evidence_type === 'structural_proxy' ? `<small>${tx(lang, '结构代理检查，未作事实核查。', 'Structural proxy; not fact-checked.')}</small>` : ''}
                  ${jsonDetails(check.evidence, lang)}
                </article>`).join('')}</div>
              </section>`;
            }).join('')}
            <p class="dr-empty dr-page-check-empty" data-page-check-empty hidden>${tx(lang, '当前筛选条件下没有检查项。', 'No checks match the selected filter.')}</p>
          </div>` : ''}
        </div>
      </details>`;
    }).join('') || empty(tx(lang, '历史结果没有采样页面证据，可重新诊断以补充。', 'No page evidence in this historical result. Run a new audit to collect it.'))}</div>
    ${preview.length ? `<div class="dr-pages-footer"><p>${tx(lang, `已展示 ${preview.length} / ${data.pages.length} 个采样页面`, `Showing ${preview.length} of ${data.pages.length} sampled pages`)}</p>
      <a class="dr-pages-more" href="#tab-site-links" data-open-site-links aria-label="${tx(lang, '在站点链接中查看更多页面', 'View more pages in Site links')}">${tx(lang, '查看更多页面 ↗', 'View more pages ↗')}</a></div>` : ''}</details>`;
}

function renderSnapshot(result, lang) {
  const d = result.discovery || {}, home = d.homepage || {}, fetch = d.fetch || {};
  const count = value => Array.isArray(value) ? value.length : null;
  const headerEntries = Object.entries(fetch.headers || {});
  const jsonLdCount = count(home.json_ld_blocks);
  const schemaTypeCount = Array.isArray(d.schema_summary?.types) ? d.schema_summary.types.length : 0;
  const titleLen = home.title ? String(home.title).length : null;
  const descLen = home.meta_description ? String(home.meta_description).length : null;
  const protocolSummary = [
    ['Robots', d.robots?.exists],
    ['Sitemap', d.sitemap?.exists],
    ['llms.txt', d.llms?.exists]
  ].map(([label, ok]) => `<span class="dr-proto-dot ${ok === true ? 'is-yes' : ok === false ? 'is-no' : 'is-na'}">${e(label)} ${ok === true ? '✓' : ok === false ? '✗' : '—'}</span>`).join('');

  return `<details class="report-section collapsible-section" id="diagnosis-snapshot">
    <summary class="dr-section-head"><div><h3>${tx(lang, '站点快照', 'Site snapshot')}</h3><p>${tx(lang, '基础数据、抓取信息、实体信号及响应头。', 'Site facts, fetch metadata, entity signals, and response headers.')}</p></div><span class="dr-summary-meta">${e(d.site_snapshot_version || 'snapshot')}</span></summary>
    <div class="dr-snapshot-body">
      <div class="dr-snap-kpis">
        <div class="dr-snap-kpi"><span>${tx(lang, 'HTTP 状态', 'HTTP status')}</span><div>${formatHttpBadge(fetch.status_code)}</div></div>
        <div class="dr-snap-kpi"><span>${tx(lang, '响应耗时', 'Response time')}</span><strong>${fetch.response_time_ms == null ? '—' : `${e(fetch.response_time_ms)} ms`}</strong></div>
        <div class="dr-snap-kpi"><span>${tx(lang, '已分析页面', 'Profiled pages')}</span><strong>${d.profiled_page_count == null ? '—' : e(d.profiled_page_count)}</strong></div>
        <div class="dr-snap-kpi"><span>${tx(lang, '首页正文词数', 'Word count')}</span><strong>${home.word_count == null ? '—' : e(Number(home.word_count).toLocaleString())}</strong></div>
        <div class="dr-snap-kpi"><span>${tx(lang, 'Schema 类型', 'Schema types')}</span><strong>${schemaTypeCount || (jsonLdCount ?? '—')}</strong></div>
        <div class="dr-snap-kpi"><span>${tx(lang, '协议文件', 'Protocols')}</span><div class="dr-proto-strip">${protocolSummary}</div></div>
      </div>

      <div class="dr-snapshot-grid">
        <section class="dr-snap-card">
          <header class="dr-snap-card-head"><h4>${tx(lang, '站点与范围', 'Site and scope')}</h4><span>${e(d.site_snapshot_version || 'snapshot')}</span></header>
          <div class="dr-snap-card-body">${metaRows([
            [tx(lang, '诊断地址', 'Requested URL'), d.url || result.url],
            [tx(lang, '最终地址', 'Final URL'), d.final_url],
            [tx(lang, '采样范围', 'Sample scope'), d.scope_root_url],
            [tx(lang, '页面语言', 'Page language'), home.lang],
            [tx(lang, '业务类型', 'Business type'), d.business_type]
          ])}</div>
        </section>

        <section class="dr-snap-card">
          <header class="dr-snap-card-head"><h4>${tx(lang, '首页核心内容', 'Homepage content')}</h4><span>${formatHtmlSize(home.html_length, lang)}</span></header>
          <div class="dr-snap-card-body">
            <div class="dr-snap-prose-list">
              <div class="dr-snap-prose-item"><div><span>Title</span>${titleLen != null ? `<small>${titleLen} ${tx(lang, '字符', 'chars')}</small>` : ''}</div><p>${e(home.title || '—')}</p></div>
              <div class="dr-snap-prose-item"><div><span>${tx(lang, '页面描述', 'Meta description')}</span>${descLen != null ? `<small>${descLen} ${tx(lang, '字符', 'chars')}</small>` : ''}</div><p>${e(home.meta_description || '—')}</p></div>
              <div class="dr-snap-prose-item"><div><span>H1</span></div><p>${e(home.h1 || '—')}</p></div>
            </div>
            <div class="dr-snap-mini-stats">
              <div><span>${tx(lang, '标题数量', 'Headings')}</span><b>${count(home.headings) ?? '—'}</b></div>
              <div><span>${tx(lang, '正文词数', 'Word count')}</span><b>${home.word_count == null ? '—' : e(Number(home.word_count).toLocaleString())}</b></div>
              <div><span>${tx(lang, '图片数量', 'Images')}</span><b>${count(home.images) ?? '—'}</b></div>
              <div><span>${tx(lang, 'HTML 体积', 'HTML size')}</span><b>${home.html_length == null ? '—' : e(home.html_length >= 1024 ? `${(home.html_length / 1024).toFixed(1)} KB` : `${home.html_length} B`)}</b></div>
            </div>
          </div>
        </section>

        <section class="dr-snap-card">
          <header class="dr-snap-card-head"><h4>${tx(lang, '发现与索引', 'Discovery and indexing')}</h4><span>${tx(lang, '协议与链接结构', 'Protocols & links')}</span></header>
          <div class="dr-snap-card-body">
            ${metaRows([['Canonical', home.canonical]])}
            <div class="dr-snap-protocol-grid">
              <div><span>Robots.txt</span>${formatBoolPill(d.robots?.exists, lang)}</div>
              <div><span>Sitemap</span>${formatBoolPill(d.sitemap?.exists, lang)}</div>
              <div><span>llms.txt</span>${formatBoolPill(d.llms?.exists, lang)}</div>
              <div><span>${tx(lang, '站外权威', 'External authority')}</span>${formatBoolPill(d.backlinks?.available, lang, [tx(lang, '已接入', 'Available'), tx(lang, '未接入', 'Unavailable')])}</div>
            </div>
            <div class="dr-snap-mini-stats dr-snap-mini-stats-3">
              <div><span>${tx(lang, '地图候选 URL', 'Sitemap URLs')}</span><b>${count(d.sitemap?.discovered_urls) ?? '—'}</b></div>
              <div><span>${tx(lang, '内部链接', 'Internal links')}</span><b>${count(home.internal_links) ?? '—'}</b></div>
              <div><span>${tx(lang, '外部链接', 'External links')}</span><b>${count(home.external_links) ?? '—'}</b></div>
            </div>
          </div>
        </section>

        <section class="dr-snap-card">
          <header class="dr-snap-card-head"><h4>${tx(lang, '结构化数据与业务实体', 'Structured data and entities')}</h4><span>${jsonLdCount != null ? `${jsonLdCount} JSON-LD` : 'Schema & Entity'}</span></header>
          <div class="dr-snap-card-body dr-snap-stack">
            ${renderSchemaSummaryBlock(d.schema_summary, jsonLdCount, lang)}
            <div class="dr-snap-divider"></div>
            ${renderEntitySignalsBlock(d.site_signals, lang)}
          </div>
        </section>

        <section class="dr-snap-card dr-snap-card-full">
          <header class="dr-snap-card-head"><h4>${tx(lang, '辅助信号（不计分）', 'Unscored auxiliary signals')}</h4><span>Open Graph · Twitter Card</span></header>
          <div class="dr-snap-card-body dr-snap-social-grid">
            <div>
              <h5>Open Graph</h5>
              ${renderMetaMap(home.open_graph, lang, tx(lang, '未检测到 Open Graph 社交分享元数据。', 'No Open Graph metadata detected.'))}
            </div>
            <div>
              <h5>Twitter Card</h5>
              ${renderMetaMap(home.twitter_cards, lang, tx(lang, '未检测到 Twitter Card 元数据。', 'No Twitter Card metadata detected.'))}
            </div>
          </div>
        </section>

        <section class="dr-snap-card dr-snap-card-full">
          <header class="dr-snap-card-head"><h4>${tx(lang, '关键响应头', 'Response headers')}</h4><span>${headerEntries.length} ${tx(lang, '项', 'headers')}</span></header>
          <div class="dr-snap-card-body">
            ${headerEntries.length ? `<div class="dr-headers-scroll"><dl class="dr-header-grid">${headerEntries.map(([key, value]) =>
              `<div><dt><code>${e(key)}</code></dt><dd>${e(plain(value))}</dd></div>`).join('')}</dl></div>`
              : `<p class="dr-snap-muted">${tx(lang, '暂无记录的 HTTP 响应头。', 'No HTTP response headers recorded.')}</p>`}
          </div>
        </section>
      </div>
    </div></details>`;
}

function renderMethod(data, result, lang) {
  const notes = cleanList([...(data.geo?.processing_notes || []), ...(!data.sgeo ? result.seo_summary?.processing_notes || [] : []), ...(result.summary?.processing_notes || []), ...(result.summary?.notices || [])]);
  return `<details class="report-section collapsible-section" id="diagnosis-method"><summary class="dr-section-head"><div><h3>${tx(lang, '计分方法与诊断说明', 'Scoring methodology and notes')}</h3></div></summary><div class="dr-method">
    ${data.geo ? `<p>${data.sgeo ? tx(lang, 'SGEO 总分 = Σ（已测维度分 × 权重）÷ 已测维度权重之和。共用检查仅保留一次，不使用 SEO、GEO 总分或维度分相加、平均。', 'SGEO is the weighted sum of measured dimension scores divided by their weight sum. Shared checks are scored once; SEO and GEO totals or dimension scores are never added or averaged.') : tx(lang, 'GEO 先逐页计分，再对页面类型等权、同类型页面等权汇总。待核验项不视为通过，暂定分仅基于已测证据，同时展示分数上下界。', 'GEO is scored per page, then equally by page type and by page within each type. Unknowns are not passes; estimates use measured evidence and include score bounds.')}</p>
    <p>${data.sgeo ? tx(lang, '站内证据用于衡量搜索与生成式检索的共同就绪度；实际收录、排名与引用需要独立观测。', 'On-site evidence measures shared readiness for search and generative retrieval. Actual indexing, rankings and citations require separate observations.') : tx(lang, '训练授权、社交卡片、一般安全响应头及站外权威不计入 GEO 总分。实际收录与 AI 引用单独验证。', 'Training permissions, social cards, general security headers, and external authority are excluded from GEO. Actual indexing and AI citations need separate verification.')}</p>
    ${data.geo.scoring_version === 'onsite-geo-v1' ? `<p>${tx(lang, '此历史版本的 llms.txt 不计分，未包含新增的速度和 URL 静态化规则。', 'This historical version does not score llms.txt and predates the loading-speed and static-URL rules.')}</p>` : ''}
    ${kv([[tx(lang, '评分版本', 'Scoring version'), data.geo.scoring_version],
      [tx(lang, '已发现候选页面', 'Known candidate pages'), data.geo.coverage?.known_candidate_pages],
      [tx(lang, '采样占候选比例', 'Sample-to-candidate ratio'), pct(data.geo.coverage?.sample_coverage)],
      [tx(lang, '范围说明', 'Scope note'), tx(lang, '该比例不代表全站覆盖率。', 'This is not whole-site coverage.')]])}` : ''}
    <ul>${notes.map(note => `<li>${e(note)}</li>`).join('')}</ul>
    ${data.seo && data.geo ? `<p>${tx(lang, 'SEO 使用自己的维度与权重，SEO 与 GEO 两项分数不取平均。', 'SEO uses its own dimensions and weights. SEO and GEO scores are not averaged.')}</p>` : ''}
    </div></details>
    ${result.observation?.provided ? `<section class="report-section">${heading(tx(lang, '独立观测（不计分）', 'Unscored observations'))}<div class="dr-method">${kv(Object.entries(result.observation.metrics || {}))}${jsonDetails(result.observation, lang)}</div></section>` : ''}`;
}

function renderBlockers(geo, lang) {
  if (!geo?.blockers?.length) return '';
  const titles = {
    '001': tx(lang, 'HTTP 获取未通过', 'HTTP fetch failed'),
    '002': tx(lang, '检索爬虫受到 robots.txt 限制', 'Search crawlers restricted by robots.txt'),
    '003': tx(lang, '检测到访问验证或登录挑战', 'Access verification or login challenge detected'),
    '008': tx(lang, '页面声明禁止索引', 'Page declares an indexing restriction'),
    '009': tx(lang, '本次抓取未提取到可读正文', 'No readable main content extracted in this fetch')
  };
  return `<aside class="dr-blockers"><strong>${tx(lang, '关键阻断', 'Critical blockers')}</strong>
    <p>${tx(lang, '涵盖抓取、正文提取和索引等环节的关键问题，请按每条原因处理。', 'Critical issues can affect fetching, content extraction, or indexing. Review the reason for each page.')}</p>
    <ul>${geo.blockers.map(blocker => {
      const page = (geo.pages || []).find(item => item.url === blocker.url);
      const checks = Object.values(page?.dimensions || {}).flatMap(dimension => dimension.checks || []);
      const check = checks.find(item => item.id === blocker.check_id);
      const evidence = { ...check?.evidence, ...blocker.evidence };
      const rule = /^(?:GEO|SGEO)-(\d{3})$/.exec(blocker.check_id || '')?.[1];
      const status = page?.status_code ?? checks.find(item => /^(?:GEO|SGEO)-001$/.test(item.id))?.evidence?.status_code ?? evidence.status_code;
      const details = [status != null ? `HTTP ${status}` : ''];
      if (rule === '009' && evidence.text_characters != null) details.push(tx(lang, `提取正文 ${evidence.text_characters} 字符`, `${evidence.text_characters} main-content characters extracted`));
      if (rule === '008') {
        details.push(...(Array.isArray(evidence.directives) ? evidence.directives.filter(Boolean) : []));
        details.push(tx(lang, '实际收录状态待独立验证', 'Actual indexing requires separate verification'));
      }
      if (rule === '002') details.push(...Object.entries(evidence.policies || {}).filter(([, allowed]) => allowed === false).map(([name]) => name));
      if (rule === '001' && evidence.error) details.push(evidence.error);
      const title = titles[rule] || tx(lang, `未通过：${blocker.reason || blocker.check_id || '站点检查'}`, `Failed check: ${blocker.reason || blocker.check_id || 'Site check'}`);
      return `<li><span>${e(title)}</span> · ${safeLink(blocker.url)}${details.filter(Boolean).length ? `<small>${e(details.filter(Boolean).join(' · '))}</small>` : ''}</li>`;
    }).join('')}</ul></aside>`;
}

export function renderDiagnosticReport({ task, host, lang = 'zh', setCachedReportHtml }) {
  const result = task?.result || {};
  const data = buildDiagnosticData(result, lang);
  host.className = 'report-shell';
  const nav = [
    ['issues', tx(lang, '问题清单', 'Issues')], ['coverage', tx(lang, '覆盖清单', 'Checklist')],
    ['dimensions', tx(lang, '维度评估', 'Dimensions')], ['actions', tx(lang, '行动建议', 'Actions')],
    ...(data.geo ? [['platforms', tx(lang, '平台检索', 'Platforms')]] : []),
    ['pages', tx(lang, '逐页证据', 'Page evidence')], ['snapshot', tx(lang, '站点快照', 'Snapshot')]
  ];
  host.innerHTML = `<div class="diagnostic-report${data.sgeo ? ' sgeo-report' : ''}" data-report-version="${data.sgeo ? 'diagnostic-report-v3-sgeo' : 'diagnostic-report-v2'}">
    ${renderOverview(task, data, lang)}<nav class="dr-nav" aria-label="${tx(lang, '报告目录', 'Report sections')}">${nav.map(([id, label]) => `<a href="#diagnosis-${id}" data-report-nav>${label}</a>`).join('')}</nav>
    ${renderBlockers(data.geo, lang)}
    ${renderIssues(data, lang)}${renderCoverage(data, lang)}${renderEvidenceProfile(data, lang)}
    ${renderDimensions(data, lang)}${renderAdvisories(data.sgeo?.advisories || data.seo?.advisories, data.sgeo ? 'SGEO' : 'SEO', lang)}${renderActions(data, result, lang)}${renderPlatforms(data, lang)}
    ${renderPages(data, lang)}${renderSnapshot(result, lang)}${renderMethod(data, result, lang)}
  </div>`;
  mountDiagnosticReport(host);
  setCachedReportHtml?.(task, lang, host.innerHTML);
}

export function mountDiagnosticReport(host) {
  if (!host?.addEventListener || !host.querySelector('.diagnostic-report') || host._diagnosticReportBound) return;
  host._diagnosticReportBound = true;
  const openSiteLinks = () => {
    const tab = host.ownerDocument?.querySelector('[data-tab="site-links"]');
    tab?.click();
    tab?.focus();
  };
  const filter = () => {
    const search = host.querySelector('[data-issue-search]')?.value.toLowerCase().trim() || '';
    const engine = host.querySelector('[data-issue-engine]')?.value || '';
    const dimension = host.querySelector('[data-issue-dimension]')?.value || '';
    const rank = host.querySelector('[data-issue-priority]')?.value || '';
    const rows = [...host.querySelectorAll('[data-issue-row]')];
    let visible = 0;
    for (const row of rows) {
      row.hidden = Boolean((search && !row.dataset.search.includes(search)) || (engine && row.dataset.engine !== engine) || (dimension && row.dataset.dimension !== dimension) || (rank && row.dataset.priority !== rank));
      if (!row.hidden) visible++;
    }
    const count = host.querySelector('[data-issue-count]');
    if (count) count.textContent = visible + ' / ' + rows.length;
    const noRows = host.querySelector('[data-issue-empty]');
    if (noRows) noRows.hidden = visible > 0;
  };
  host.addEventListener('input', event => { if (event.target.matches('[data-issue-search]')) filter(); });
  host.addEventListener('change', event => { if (event.target.matches('[data-issue-engine], [data-issue-dimension], [data-issue-priority]')) filter(); });
  host.addEventListener('click', event => {
    const filterBtn = event.target?.closest?.('[data-page-check-filter]');
    if (filterBtn?.hasAttribute?.('data-page-check-filter')) {
      const box = filterBtn.closest('.dr-page-checks');
      const mode = filterBtn.dataset.pageCheckFilter;
      box?.querySelectorAll('[data-page-check-filter]').forEach(btn => {
        const active = btn === filterBtn;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-pressed', String(active));
      });
      box?.querySelectorAll('[data-page-dim]').forEach(group => {
        let shown = 0;
        group.querySelectorAll('[data-check-status]').forEach(card => {
          const st = card.dataset.checkStatus;
          const hide = mode === 'attention' ? !['fail', 'partial', 'unknown'].includes(st)
            : mode === 'pass' ? st !== 'pass' : false;
          card.hidden = hide;
          if (!hide) shown++;
        });
        group.hidden = shown === 0;
      });
      const emptyEl = box?.querySelector('[data-page-check-empty]');
      if (emptyEl) {
        const anyVisible = [...(box?.querySelectorAll('[data-page-dim]') || [])].some(g => !g.hidden);
        emptyEl.hidden = anyVisible;
      }
      return;
    }
    const link = event.target?.closest?.('a[data-report-nav], a[data-open-pages], a[data-open-site-links]');
    if (!link) return;
    // The workspace reloads on popstate; keep report navigation inside this view.
    event.preventDefault();
    if (link.hasAttribute('data-open-site-links')) {
      openSiteLinks();
      return;
    }
    const target = host.querySelector(link.getAttribute('href'));
    if (target?.tagName === 'DETAILS') {
      target.open = true;
    } else {
      target?.querySelectorAll?.(':scope > details')?.forEach(panel => { panel.open = true; });
    }
    if (link.hasAttribute('data-open-pages')) {
      const pages = [...(target?.querySelectorAll('.dr-page') || [])];
      const page = link.dataset.targetPage ? pages.find(item => item.dataset.pageUrl === link.dataset.targetPage) : pages[0];
      if (!page && link.dataset.targetPage) {
        openSiteLinks();
        return;
      }
      if (page) {
        page.open = true;
        page.scrollIntoView({ block: 'start' });
        return;
      }
    }
    target?.scrollIntoView({ block: 'start' });
  });
}
