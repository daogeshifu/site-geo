import { tx } from './shared.js';

const SEO_NAMES = [
  ['Robots', 'Robots'], ['站点地图', 'Sitemap'], ['数据追踪', 'Analytics'],
  ['HTTPS', 'HTTPS'], ['主域统一', 'Host'], ['URL 规范', 'URL'],
  ['结构化数据', 'Schema'], ['HTTP 状态', 'HTTP status'], ['移动适配', 'Mobile'],
  ['页面性能', 'Performance'], ['多语言', 'Hreflang'], ['索引指令', 'Noindex'],
  ['JS 渲染', 'Rendering'], ['页面标题', 'Title'], ['页面描述', 'Description'],
  ['标题层级', 'Headings'], ['规范链接', 'Canonical'], ['语言声明', 'Language'],
  ['图片文本', 'Image alt'], ['内部链接', 'Internal links'], ['页面体量', 'Payload'],
  ['图片加载', 'Image loading'], ['内容深度', 'Content depth'], ['内容可信度', 'E-E-A-T'],
  ['内容引用', 'Citability'], ['AI 可见性', 'AI visibility']
];
const GEO_DIMENSIONS = {
  access: ['可获取：访问与抓取可达性', 'Retrievable: Access and crawlability'],
  discovery: ['可获取：页面发现与可索引性', 'Retrievable: Discovery and indexability'],
  extraction: ['可理解：正文读取与信息提取', 'Understandable: Content extraction'],
  semantics: ['可理解：元数据与实体语义', 'Understandable: Metadata and entity semantics'],
  answers: ['可引用：内容价值与答案适配', 'Citable: Content and answer readiness'],
  trust: ['可推荐：站内可信度与时效性', 'Recommendable: On-site trust and freshness']
};
const SGEO_DIMENSIONS = {
  access: ['可获取：技术SEO', 'Retrievable: Technical SEO'],
  discovery: ['可获取：索引与站内架构', 'Retrievable: Indexing and site architecture'],
  extraction: ['可理解：渲染与内容提取', 'Understandable: Rendering and content extraction'],
  semantics: ['可理解：结构化数据与TDK', 'Understandable: Structured data and TDK'],
  answers: ['可引用：内容SEO与答案适配', 'Citable: Content SEO and answer readiness'],
  trust: ['可推荐：E-E-A-T与时效', 'Recommendable: E-E-A-T and freshness']
};
const SGEO_SUMMARIES = {
  access: ['HTTP/主域/混合内容、AI 检索与渲染资源放行、WAF 探针、TTFB、移动适配、体量阻塞与图片尺寸防抖。', 'HTTP/host/mixed content, AI & render-asset robots, WAF probes, TTFB, mobile readiness, payload/blocking and image CLS.'],
  discovery: ['导航内链与坏链/nofollow、Sitemap 目标可用性、Canonical 等价、索引指令、llms.txt/Markdown 与 URL 规范。', 'Navigation/broken links/nofollow, Sitemap target eligibility, canonical equivalence, indexing, llms.txt/Markdown and URL hygiene.'],
  extraction: ['初始 HTML 直出与反 CSR 空壳、语义表格载体、内容与链接图片 Alt，以及原始与渲染 DOM（含 TDK/Schema）一致性。', 'Initial HTML anti-CSR extraction, semantic tables, image alt text, and raw/rendered DOM parity including TDK and Schema.'],
  semantics: ['TDK 唯一性与 BCP47 语言一致性、实体 @id/sameAs/BreadcrumbList、Schema.org（兼容 Microdata/RDFa）及 Hreflang 互返。', 'Distinct TDK & BCP47 lang, entity @id/sameAs/BreadcrumbList, Schema.org (with Microdata/RDFa fallback) and hreflang reciprocity.'],
  answers: ['单 H1 与主题聚焦、首段结论/定义块/问答摘要、标题层级与自包含段落、模板内容深度、跨页正文去重与量化低冗余。', 'Single H1 & topic focus, opening answers/definitions/Q&A, clean hierarchy, content depth, cross-page deduplication and concrete metrics.'],
  trust: ['发布主体/作者简介与合规信任页、可追溯出处与方法论、机器可读日期/版本/报价与跨页结构化事实一致性。', 'Publisher/author & trust policies, traceable sources/methodology, machine-readable dates/versions/pricing and cross-page consistency.']
};
const GEO_DIAGNOSTICS = [
  ['HTTP / HTTPS / 主域 / 重定向', 'HTTP / HTTPS / Host / Redirects'],
  ['robots.txt / AI 检索爬虫 / Content-Signal', 'robots.txt / AI retrieval crawlers / Content-Signal'],
  ['CDN / WAF / AI 爬虫探针 / 访问挑战', 'CDN / WAF / AI crawler probes / Challenges'],
  ['HTTP / 抓取稳定性', 'HTTP / Fetch stability'],
  ['导航链接 / 语义锚文本', 'Navigation / Semantic anchors'],
  ['XML Sitemap / lastmod / 发现覆盖', 'XML Sitemap / lastmod / Discovery'],
  ['Canonical / HTTP Link / 重定向', 'Canonical / HTTP Link / Redirects'],
  ['Meta Robots / X-Robots-Tag', 'Meta Robots / X-Robots-Tag'],
  ['初始 HTML 正文 / 反 CSR 空壳', 'Initial HTML content / Anti-CSR shell'],
  ['语义表格 / 列表 / 代码 / 图片 Alt', 'Semantic tables / Lists / Code / Image alt'],
  ['原始 HTML / 渲染 DOM 一致性', 'Raw HTML / Rendered DOM consistency'],
  ['Title / 单 H1 / 正文主题', 'Title / Single H1 / Body topic'],
  ['首段结论 / 问答标题 / TL;DR 摘要', 'Opening answer / Q&A headings / TL;DR'],
  ['段落指代 / 标题层级', 'Paragraph context / Heading hierarchy'],
  ['页面任务 / 规格对比 / 核心信息', 'Page task / Comparison / Core details'],
  ['量化数据 / 重复段落 / 空泛表达', 'Concrete metrics / Duplicate / Vague copy'],
  ['Author / Publisher / Organization / 责任团队', 'Author / Publisher / Organization / Team'],
  ['关键主张 / 出处链接 / 参考来源区', 'Key claims / Source links / References'],
  ['datePublished / dateModified / 版本 / 报价', 'datePublished / dateModified / Version / Price'],
  ['跨页实体 / 报价 / 事实一致性', 'Cross-page entity / Price / Fact consistency'],
  ['Title / Description / HTML lang', 'Title / Description / HTML lang'],
  ['name / @id / sameAs / about / mentions', 'name / @id / sameAs / about / mentions'],
  ['JSON-LD / Schema.org / 正文一致', 'JSON-LD / Schema.org / Visible alignment'],
  ['llms.txt / llms-full.txt / Markdown 直出', 'llms.txt / llms-full.txt / Markdown delivery'],
  ['TTFB / HTML 获取耗时', 'TTFB / HTML fetch duration'],
  ['静态路径 / 查询参数 / 会话标识 / 哈希路由', 'Clean paths / Query parameters / Session IDs / Hash routes'],
  ['HTML 体量 / 正文信噪比', 'HTML payload / Content-to-noise ratio'],
  ['Hreflang / 多语言区域标记', 'Hreflang / Multilingual annotations']
];
export const geoDimensionName = (key, fallback, lang) => Array.isArray(GEO_DIMENSIONS[key]) ? tx(lang, ...GEO_DIMENSIONS[key]) : fallback || key;
export const sgeoDimensionName = (key, fallback, lang) => SGEO_DIMENSIONS[key] ? tx(lang, ...SGEO_DIMENSIONS[key]) : fallback || key;
const sgeoDiagnosticName = (id, fallback, lang) => {
  const extra = {
    'SGEO-001': tx(lang, 'HTTP / HTTPS / 主域 / 混合内容 / 安全头', 'HTTP / HTTPS / Host / Mixed content / Headers'),
    'SGEO-002': tx(lang, 'robots.txt / AI 爬虫 / 渲染资源', 'robots.txt / AI crawlers / Render assets'),
    'SGEO-005': tx(lang, '导航内链 / 站内坏链 / Nofollow / 孤儿页', 'Navigation / Broken links / Nofollow / Orphans'),
    'SGEO-010': tx(lang, '语义表格 / 列表 / 代码载体', 'Semantic tables / Lists / Code containers'),
    'SGEO-021': 'Title / Description / HTML lang',
    'SGEO-027': tx(lang, 'Viewport / 缩放 / 移动端布局', 'Viewport / Zoom / Mobile layout'),
    'SGEO-028': tx(lang, 'HTML 体量 / 信噪比 / 渲染阻塞', 'HTML payload / Signal ratio / Render blocking'),
    'SGEO-029': tx(lang, '图片加载 / 宽高防 CLS / 文件名', 'Image loading / Dimensions (CLS) / Filenames'),
    'SGEO-030': tx(lang, 'Hreflang / 互返 / 多语言区域标记', 'Hreflang / Reciprocity / Multilingual'),
    'SGEO-031': tx(lang, '内容图片 / 链接图片 Alt 文本', 'Content & linked image Alt text'),
    'SGEO-032': tx(lang, '跨页重复正文去重（5-gram）', 'Cross-page duplicate body copy (5-gram)')
  };
  return extra[id] || geoDiagnosticName(id.replace('SGEO-', 'GEO-'), fallback, lang);
};
export const geoDiagnosticName = (id, fallback, lang) => {
  const match = /^GEO-(\d{3})$/.exec(String(id));
  const names = match && GEO_DIAGNOSTICS[Number(match[1]) - 1];
  return names ? tx(lang, ...names) : fallback || tx(lang, '站点检查', 'Site check');
};
const CATEGORY_NAMES = {
  'Technical SEO': '技术 SEO', 'Content Quality': '内容质量', 'On-Page SEO': '页面 SEO',
  'Schema': '结构化数据', 'Core Web Vitals / Performance': '性能体验',
  'Performance': '性能体验', 'AI Search / GEO': 'AI 搜索 / GEO',
  'Image SEO': '图片 SEO', 'International SEO': '国际 SEO', 'Measurement': '数据衡量'
};
const STATES = {
  pass: ['通过', 'Pass'], fail: ['待整改', 'Needs work'], partial: ['部分满足', 'Partial'],
  unknown: ['待核验', 'Unverified'], na: ['不适用', 'N/A'], blocked: ['存在阻断', 'Blocked'],
  provisional: ['暂定评分', 'Provisional'], unverified: ['待核验', 'Unverified'],
  ready: ['就绪', 'Ready'], needs_work: ['待优化', 'Needs work'],
  critical: ['严重', 'Critical'], poor: ['较弱', 'Poor'], fair: ['一般', 'Fair'],
  good: ['良好', 'Good'], strong: ['优秀', 'Strong']
};
export const reportState = (state, lang) => STATES[state] ? tx(lang, ...STATES[state]) : state || '—';
export const localizeCategory = (name, lang) => lang === 'zh' ? CATEGORY_NAMES[name] || name : name;
export const checkName = (id, fallback, lang) => {
  const names = SEO_NAMES[Number(String(id).replace('CHK-', '')) - 1];
  return names ? tx(lang, ...names) : fallback || tx(lang, '站点检查', 'Site check');
};
export const displayNumber = value => value == null || !Number.isFinite(Number(value)) ? '—' : String(Math.round(Number(value) * 10) / 10);
export const displayPercent = value => value == null ? '—' : displayNumber(Number(value) * 100) + '%';
export const sortIssues = issues => [...issues].sort((a, b) =>
  (Number(String(a.priority || 'P4').slice(1)) - Number(String(b.priority || 'P4').slice(1))) ||
  (({ critical: 0, high: 1, medium: 2, low: 3 }[a.severity] ?? 4) -
   ({ critical: 0, high: 1, medium: 2, low: 3 }[b.severity] ?? 4)));

function geoPriority(check) {
  return check.blocker ? 'P0' : ['access', 'extraction', 'discovery'].includes(check.dimension) ? 'P1' : 'P2';
}

function geoChecks(geo, lang, engine = 'GEO') {
  const dimensionName = engine === 'SGEO' ? sgeoDimensionName : geoDimensionName;
  const byId = new Map();
  for (const [key, dimension] of Object.entries(geo?.dimensions || {})) {
    for (const check of dimension.checks || []) byId.set(check.id, { ...check, category: dimensionName(dimension.key || key, dimension.label, lang), dimension: check.dimension || dimension.key || key });
  }
  for (const page of geo?.pages || []) {
    for (const [key, dimension] of Object.entries(page.dimensions || {})) {
      for (const check of dimension.checks || []) {
        if (!byId.has(check.id)) byId.set(check.id, { ...check, category: dimensionName(dimension.key || key, dimension.label, lang), dimension: check.dimension || dimension.key || key, fromPage: true });
      }
    }
  }
  return [...byId.values()].map(check => {
    const occurrences = (geo.pages || []).flatMap(page =>
      Object.values(page.dimensions || {}).flatMap(dimension =>
        (dimension.checks || []).filter(item => item.id === check.id).map(item => ({ ...item, url: page.url }))));
    const counts = occurrences.length ? occurrences.reduce((acc, item) => {
      acc[item.status] = (acc[item.status] || 0) + 1;
      return acc;
    }, {}) : check.evidence?.page_status_counts || {};
    const affected = occurrences.filter(item => ['fail', 'partial'].includes(item.status) || item.blocker);
    const unknown = occurrences.filter(item => item.status === 'unknown');
    let status = check.status || 'unknown';
    if (occurrences.length) {
      status = affected.length ? (counts.fail === occurrences.length ? 'fail' : 'partial')
        : unknown.length ? 'unknown' : counts.pass ? 'pass' : 'na';
    } else if (status === 'partial' && counts.unknown && !counts.fail && !counts.partial) {
      status = 'unknown';
    }
    const blocker = Boolean(check.blocker || occurrences.some(item => item.blocker));
    const priority = geoPriority({ ...check, blocker });
    return {
      ...check, engine, status, blocker, priority, counts,
      diagnostic_name: engine === 'SGEO' ? sgeoDiagnosticName(check.id, check.label, lang) : geoDiagnosticName(check.id, check.label, lang),
      label: check.label || check.id, summary: check.label || check.id,
      affected_urls: [...new Set(affected.map(item => item.url))],
      unknown_urls: [...new Set(unknown.map(item => item.url))],
      occurrences, evidence: occurrences.length ? occurrences.map(item => ({ url: item.url, status: item.status, evidence: item.evidence })) : check.evidence,
      recommendation: affected.find(item => item.recommendation)?.recommendation || unknown.find(item => item.recommendation)?.recommendation || check.recommendation ||
        (status === 'unknown' ? tx(lang, '补充抓取或人工核验记录，再确认此项。', 'Collect fetch or manual verification evidence before confirming this check.') : ''),
      impact: check.impact || (check.evidence_type === 'structural_proxy'
        ? tx(lang, '影响信息提取与答案准备度；结构检查不能代替事实核查。', 'Affects extraction and answer readiness; structural checks do not verify facts.')
        : tx(lang, '影响页面的发现、读取或检索准备度。', 'Affects page discovery, reading, or retrieval readiness.'))
    };
  });
}

export function buildDiagnosticData(result = {}, lang = 'zh') {
  const sgeo = result.sgeo;
  const seo = sgeo ? null : result.seo;
  const geo = sgeo || result.geo;
  const seoVersion = seo?.scoring_version || (geo ? result.seo_summary : result.summary)?.scoring_version || 'seo-audit-v1';
  const engine = sgeo ? 'SGEO' : 'GEO';
  const dimensionName = sgeo ? sgeoDimensionName : geoDimensionName;
  const seoChecks = (seo?.coverage_checks || []).map(check => ({
    ...check, engine: 'SEO', label: checkName(check.id, check.check, lang),
    category: localizeCategory(check.category, lang), status: check.status || 'unknown'
  }));
  const checks = [...seoChecks, ...geoChecks(geo, lang, engine)];
  const seoIssues = (seo?.issues_table || []).map(issue => {
    const match = seoChecks.find(check => check.summary === issue.description) ||
      seoChecks.find(check => check.evidence === issue.evidence && check.category === localizeCategory(issue.category, lang));
    return {
      ...issue, id: issue.issue_id, engine: 'SEO', label: issue.check_item || checkName(match?.id, issue.description, lang),
      category: localizeCategory(issue.category, lang), summary: issue.description, impact: issue.seo_impact,
      affected_urls: [], status: 'fail'
    };
  });
  const issues = sortIssues([...seoIssues, ...checks.filter(check => check.engine !== 'SEO' &&
    (check.status === 'fail' || check.status === 'partial' || check.blocker))]);
  const ruleChecklist = new Set([
    'CHK-001', 'CHK-002', 'CHK-008', 'CHK-009', 'CHK-011', 'CHK-012', 'CHK-013',
    'CHK-014', 'CHK-015', 'CHK-016', 'CHK-017', 'CHK-018', 'CHK-019', 'CHK-020',
    'CHK-021', 'CHK-022', 'CHK-023', 'CHK-025', 'CHK-026'
  ]);
  const pending = checks.filter(check => !(seo?.rule_scores && check.engine === 'SEO' && ruleChecklist.has(check.id))
    && (check.status === 'unknown' || (check.counts?.unknown || 0) > 0));
  for (const rules of Object.values(seo?.rule_scores || {})) {
    for (const row of rules.filter(rule => ['unknown', 'incomplete'].includes(rule.status))) {
      pending.push({ id: row.key, label: row.title,
        unknown_urls: [...new Set((row.evidence || []).filter(item => item.value == null && !item.na).map(item => item.url))] });
    }
  }
  const dimensions = [
    ...Object.values(seo?.dimensions || {}).map(dimension => {
      const weighted = seo?.weighted_scores?.[dimension.key] || {};
      return {
        ...dimension, engine: 'SEO', label: localizeCategory(dimension.label || dimension.key, lang),
        normalized_weight: weighted.normalized_weight ?? dimension.weight,
        weighted_value: weighted.weighted_value,
        earned_points: dimension.earned_points ?? weighted.earned_points,
        measured_points: dimension.measured_points ?? weighted.measured_points,
        applicable_points: dimension.applicable_points ?? weighted.applicable_points,
        evidence_coverage: dimension.evidence_coverage ?? weighted.evidence_coverage
      };
    }),
    ...Object.entries(geo?.dimensions || {}).map(([key, dimension]) => ({ ...dimension, key: dimension.key || key,
      label: dimensionName(dimension.key || key, dimension.label, lang),
      summary: sgeo && SGEO_SUMMARIES[dimension.key || key] ? tx(lang, ...SGEO_SUMMARIES[dimension.key || key]) : dimension.summary,
      engine, normalized_weight: dimension.weight }))
  ];
  const pages = new Map();
  for (const page of geo?.pages || []) pages.set(page.url, { url: page.url, geo: page });
  for (const page of seo?.sampled_pages || []) pages.set(page.url, { ...pages.get(page.url), url: page.url, seo: page });
  const counts = Object.fromEntries(['pass', 'fail', 'partial', 'unknown', 'na'].map(state =>
    [state, checks.filter(check => check.status === state).length]));
  return { seo, seoVersion, geo, sgeo, checks, issues, pending, dimensions, pages: [...pages.values()], counts };
}

export function platformPolicies(geo) {
  const baseCrawlers = ['OAI-SearchBot', 'PerplexityBot', 'Claude-SearchBot', 'Googlebot', 'bingbot'];
  const extraOrder = ['ChatGPT-User', 'Perplexity-User', 'Claude-User', 'Baiduspider', 'Bytespider', 'Kimi-SearchBot'];
  const seen = new Set();
  for (const page of geo?.pages || []) {
    const check = Object.values(page.dimensions || {}).flatMap(dimension => dimension.checks || []).find(item => ['GEO-002', 'SGEO-002'].includes(item.id));
    for (const key of Object.keys(check?.evidence?.policies || {})) seen.add(key);
  }
  const crawlers = [
    ...baseCrawlers,
    ...extraOrder.filter(name => seen.has(name))
  ];
  return crawlers.map(crawler => {
    const pages = (geo?.pages || []).map(page => {
      const check = Object.values(page.dimensions || {}).flatMap(dimension => dimension.checks || []).find(item => ['GEO-002', 'SGEO-002'].includes(item.id));
      return { url: page.url, allowed: check?.evidence?.policies?.[crawler] ?? null };
    });
    const allowed = pages.filter(page => page.allowed === true).length;
    const blocked = pages.filter(page => page.allowed === false).length;
    return { crawler, pages, allowed, blocked, unknown: pages.length - allowed - blocked };
  });
}

