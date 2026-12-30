import {icon} from './ui.js';

const LEADING_PAGES = 3;
export const EMPTY_PAGE_MESSAGE = 'No records on this page yet.';

export function paginationPageLimit(pages) {
  return pages < 9 ? Math.max(1, pages) + 1 : pages;
}

function visiblePages(current, count, leading) {
  const first = Array.from({length: Math.min(leading, count)}, (_, index) => index);
  return [...new Set([...first, current, count - 1])].sort((a, b) => a - b);
}

class PaginationControls extends HTMLElement {
  observer = new ResizeObserver(() => this.dispatchEvent(new Event('resize')));

  connectedCallback() {
    this.observer.observe(this);
  }

  disconnectedCallback() {
    this.observer.disconnect();
  }
}

customElements.define('fm-pagination-controls', PaginationControls);

export function createPagination(label, onPage, {exactPages = false} = {}) {
  const root = document.createElement('nav');
  root.className = 'pagination-bar no-print';
  root.setAttribute('aria-label', `${label} pagination`);
  root.innerHTML = `
    <div class="pagination-summary" aria-live="polite">
      <strong data-page-summary></strong><span data-counter></span>
    </div>
    <fm-pagination-controls class="pagination-controls">
      <button type="button" data-page="previous" aria-label="Previous page" title="Previous page">${icon('chevron-left', 16)}</button>
      <div class="pagination-numbers"></div>
      <button type="button" data-page="next" aria-label="Next page" title="Next page">${icon('chevron-right', 16)}</button>
    </fm-pagination-controls>`;
  const controls = root.querySelector('.pagination-controls');
  const previous = root.querySelector('[data-page="previous"]');
  const next = root.querySelector('[data-page="next"]');
  const numbers = root.querySelector('.pagination-numbers');
  const summary = root.querySelector('[data-page-summary]');
  const counter = root.querySelector('[data-counter]');
  let current = 0;
  let count = 2;
  let busy = false;
  let numberKey = '';

  function renderNumbers(focusCurrent = false) {
    const width = controls.getBoundingClientRect().width;
    const boxWidth = numbers.firstElementChild?.getBoundingClientRect().width;
    let visible = visiblePages(current, count, LEADING_PAGES);
    if (width && boxWidth) {
      const style = getComputedStyle(controls);
      const gap = parseFloat(style.columnGap) || 0;
      const ellipsisWidth = parseFloat(style.getPropertyValue('--page-ellipsis')) || 0;
      const arrowWidth = previous.getBoundingClientRect().width + next.getBoundingClientRect().width;
      const available = width - arrowWidth - 2 * gap;
      const widthWithGaps = pages => pages.reduce((size, page, index) => {
        const hasGap = index > 0 && page > pages[index - 1] + 1;
        return size + boxWidth + (hasGap ? ellipsisWidth : 0);
      }, 0);
      for (let leading = LEADING_PAGES - 1; leading > 0 && widthWithGaps(visible) > available; leading--) {
        visible = visiblePages(current, count, leading);
      }
    }
    const key = `${visible.join('/')}/${current}`;
    const focused = document.activeElement;
    if (key !== numberKey) {
      const focusedIndex = numbers.contains(focused) ? focused.dataset.pageIndex : undefined;
      numberKey = key;
      numbers.innerHTML = visible.map((page, index) => {
        const hasGap = index > 0 && page > visible[index - 1] + 1;
        const gap = hasGap ? '<span class="pagination-gap" aria-hidden="true">…</span>' : '';
        return gap + `<button type="button" data-page-index="${page}" aria-label="Page ${page + 1}"
          ${page === current ? 'aria-current="page"' : ''}>${page + 1}</button>`;
      }).join('');
      if (!focusCurrent && focusedIndex !== undefined) {
        const previousFocus = numbers.querySelector(`[data-page-index="${focusedIndex}"]`);
        if (previousFocus) previousFocus.focus({preventScroll: true});
        else focusCurrent = true;
      }
    }
    if (focusCurrent) numbers.querySelector('[aria-current="page"]').focus({preventScroll: true});
  }

  function update(page, pages, {loading = false, detail = ''} = {}) {
    current = page;
    count = exactPages ? Math.max(1, pages) : paginationPageLimit(pages);
    busy = loading;
    const focused = document.activeElement;
    const refocus = (focused === previous && page === 0)
      || (focused === next && page >= count - 1);
    previous.disabled = page === 0;
    next.disabled = page >= count - 1;
    root.setAttribute('aria-busy', String(loading));
    summary.textContent = `Page ${page + 1} of ${count}`;
    counter.textContent = detail;
    counter.hidden = !detail;
    numbers.style.setProperty('--page-digits', String(count).length);
    renderNumbers(refocus);
  }

  controls.addEventListener('resize', () => renderNumbers());
  root.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || busy) return;
    const page = button.dataset.pageIndex === undefined
      ? current + (button === previous ? -1 : 1)
      : Number(button.dataset.pageIndex);
    if (page >= 0 && page < count && page !== current) onPage(page);
  });

  update(0, 1);
  return {root, update};
}

export function paginateView(container, {label, selector, pageSize = 12}) {
  let page = 0;
  const pagination = createPagination(label, next => {
    page = next;
    refresh();
  });

  function refresh(reset = false, target) {
    const items = container.querySelectorAll(selector);
    if (target && container.contains(target)) page = Math.max(0, Math.floor([...items].indexOf(target) / pageSize));
    const pages = Math.ceil(items.length / pageSize);
    page = reset ? 0 : Math.min(page, paginationPageLimit(pages) - 1);
    const first = page * pageSize;
    items.forEach((item, index) => {
      item.classList.toggle('pagination-off-page', index < first || index >= first + pageSize);
    });
    pagination.update(page, pages, {detail: page > 0 && first >= items.length ? EMPTY_PAGE_MESSAGE : ''});
  }

  container.after(pagination.root);
  refresh();
  return refresh;
}
