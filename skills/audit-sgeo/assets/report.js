(() => {
  'use strict';
  const id = name => document.getElementById(name);
  const all = selector => Array.from(document.querySelectorAll(selector));
  const rows = all('#rows tr'), pages = all('.page'), links = all('#inventory tr');
  const size = 25;
  let current = 0;
  function filterRows() {
    let count = 0;
    for (const row of rows) {
      row.hidden = ['priority', 'dimension'].some(key => id(key).value && id(key).value !== row.dataset[key]);
      if (!row.hidden) count++;
    }
    id('count').textContent = count + ' / ' + rows.length + ' 项';
    id('empty').hidden = count > 0;
  }
  function filterPages() {
    const query = id('page-query').value.trim().toLowerCase();
    pages.forEach(page => page.hidden = !page.querySelector('summary').textContent.toLowerCase().includes(query));
    id('no-page').hidden = pages.some(page => !page.hidden);
  }
  function inventory(reset = false, printAll = false) {
    const filter = id('link-filter').value;
    const query = id('link-query').value.trim().toLowerCase();
    const found = links.filter(row => (!filter || row.dataset.kind.split(' ').includes(filter)) &&
      row.cells[0].textContent.toLowerCase().includes(query));
    const last = Math.max(0, Math.ceil(found.length / size) - 1);
    current = reset ? 0 : Math.min(last, Math.max(0, current));
    links.forEach(row => row.hidden = true);
    (printAll ? found : found.slice(current * size, (current + 1) * size)).forEach(row => row.hidden = false);
    id('position').textContent = found.length ? (current + 1) + ' / ' + (last + 1) : '无匹配链接';
    id('link-count').textContent = found.length + ' / ' + links.length + ' 个链接';
    id('prev').disabled = current === 0;
    id('next').disabled = current >= last;
  }
  function navigate() {
    const key = location.hash.slice(1);
    const active = key === 'links' ? 'links' : 'report';
    for (const name of ['links', 'report']) {
      id(name).hidden = active !== name;
      if (active === name) id(name + 'Tab').setAttribute('aria-current', 'page');
      else id(name + 'Tab').removeAttribute('aria-current');
    }
    const target = id(key);
    if (!target || key === 'report' || key === 'links') {
      if (key === active) window.scrollTo(0, 0);
      return;
    }
    if (target.matches('.page')) {
      if (target.hidden) { id('page-query').value = ''; filterPages(); }
      target.open = true;
    }
    if (target.matches('#rows tr') && target.hidden) {
      id('priority').value = id('dimension').value = ''; filterRows();
    }
    if (target.tagName === 'DETAILS') target.open = true;
    for (let item = target.parentElement; item; item = item.parentElement) {
      if (item.tagName === 'DETAILS') item.open = true;
    }
    target.scrollIntoView({block:'start'});
  }
  id('priority').onchange = id('dimension').onchange = filterRows;
  all('[data-filter]').forEach(button => button.onclick = () => {
    const value = button.dataset.filter;
    id('priority').value = id('priority').value === value ? '' : value;
    id('dimension').value = '';
    filterRows();
    id('rows').closest('.scroll').scrollTop = 0;
  });
  id('page-query').oninput = filterPages;
  id('link-query').oninput = id('link-filter').onchange = () => inventory(true);
  id('prev').onclick = () => { current--; inventory(); id('links').scrollIntoView(); };
  id('next').onclick = () => { current++; inventory(); id('links').scrollIntoView(); };
  window.addEventListener('hashchange', navigate);
  document.addEventListener('click', e => {
    const a = e.target.closest('a[href^="#"]');
    if (a && a.hash === location.hash) { e.preventDefault(); navigate(); }
  });
  id('print').onclick = () => window.print();
  let closed = [];
  window.addEventListener('beforeprint', () => {
    closed = all('.view:not([hidden]) details:not([open])');
    closed.forEach(item => item.open = true);
    inventory(false, true);
  });
  window.addEventListener('afterprint', () => {
    closed.forEach(item => item.open = false);
    inventory();
  });
  filterRows(); filterPages(); inventory(); navigate();
})();
