/* US listing only. No network calls or domestic/account state dependencies. */
(() => {
  'use strict';
  const PAGE_SIZE = 10;
  const $ = (id) => document.getElementById(id);
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const finite = (value) => typeof value === 'number' && Number.isFinite(value);
  const money = (value, compact = false) => !finite(value) || value <= 0 ? '—' :
    new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD',
      notation: compact ? 'compact' : 'standard', maximumFractionDigits: 2}).format(value);
  const change = (value) => finite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(2)}%` : '—';
  const direction = (value) => finite(value) ? (value > 0 ? 'up' : value < 0 ? 'down' : '') : '';
  const sector = (stock) => stock.sector || '업종 미확인';
  const rank = (stock) => finite(stock.rank) ? stock.rank : Infinity;
  let data;
  try {
    data = JSON.parse($('top100-data').textContent);
    if (data.schema_version !== 1 || !Array.isArray(data.stocks)) throw new Error('Invalid payload');
  } catch (_) {
    $('stockArea').replaceChildren(node('p', 'empty-state', '데이터를 읽을 수 없습니다. 다음 갱신을 기다려 주세요.'));
    $('snapshotInfo').textContent = '데이터 오류 · 기준일 확인 불가';
    return;
  }
  const stocks = data.stocks.filter((stock) => stock && typeof stock.ticker === 'string');
  const extras = Array.isArray(data.extras) ? data.extras.filter((stock) => stock && typeof stock.ticker === 'string') : [];
  // 내재가치 점수: 통합 매력도의 내재가치 항목과 같은 식. V = √(하단×상단), 주가/V 0.5배=100점, 1배=50점, 2배=25점, 4배=0점
  const ivScore = (stock) => {
    const v = stock.intrinsic;
    if (!v || v.status !== 'ok' || !finite(v.low) || !finite(v.high) || v.low <= 0 || !finite(stock.price_usd) || stock.price_usd <= 0) return null;
    const x = Math.log(Math.sqrt(v.low * v.high) / stock.price_usd);
    return Math.max(0, Math.min(100, 50 + 50 * x / (x >= 0 ? Math.log(2) : Math.log(4))));
  };
  [stocks, extras].forEach((items) => {
    items.forEach((stock) => { stock.iv_score = ivScore(stock); });
    items.filter((stock) => stock.iv_score !== null).sort((a, b) => b.iv_score - a.iv_score || rank(a) - rank(b))
      .forEach((stock, i) => { stock.iv_rank = i + 1; });
  });
  let page = 1;
  let view = 'rank';
  let universe = 'stocks';
  $('universeControl').hidden = extras.length === 0;
  const sectorCounts = new Map();
  stocks.forEach((stock) => sectorCounts.set(sector(stock), (sectorCounts.get(sector(stock)) || 0) + 1));
  function fillSectorOptions(items) {
    const itemCounts = new Map();
    items.forEach((stock) => itemCounts.set(sector(stock), (itemCounts.get(sector(stock)) || 0) + 1));
    const all = node('option', '', '전체 업종');
    all.value = '';
    $('sectorFilter').replaceChildren(all);
    [...itemCounts.keys()].sort((a, b) => a.localeCompare(b, 'ko')).forEach((name) => {
      const option = node('option', '', `${name} (${itemCounts.get(name)})`);
      option.value = name;
      $('sectorFilter').append(option);
    });
  }
  fillSectorOptions(stocks);
  const counts = {up: 0, down: 0, flat: 0, missing: 0};
  const FAVORITES_KEY = 'kospi10000.us.top100.favorites.v1';
  let favorites = new Set();
  let storageAvailable = true;
  const knownTickers = () => new Set([...stocks, ...extras].map((stock) => stock.ticker));
  try {
    const stored = JSON.parse(window.localStorage.getItem(FAVORITES_KEY) || '[]');
    const known = knownTickers();
    if (Array.isArray(stored)) favorites = new Set(stored.filter((ticker) => typeof ticker === 'string' && known.has(ticker)));
  } catch (_) {
    favorites = new Set();
  }
  const updateFavoriteCount = () => { $('favCount').textContent = String(favorites.size); };
  function saveFavorites() {
    try {
      window.localStorage.setItem(FAVORITES_KEY, JSON.stringify([...favorites]));
      storageAvailable = true;
    } catch (_) {
      storageAvailable = false;
    }
    $('storageStatus').textContent = storageAvailable ? '' : '이 브라우저에서는 즐겨찾기를 저장할 수 없습니다. 현재 화면에서만 유지됩니다.';
  }
  updateFavoriteCount();
  stocks.forEach((stock) => {
    const value = stock.change_pct;
    counts[!finite(value) ? 'missing' : value > 0 ? 'up' : value < 0 ? 'down' : 'flat'] += 1;
  });
  [['커버리지', stocks.length, ''], ['상승', counts.up, 'up'], ['하락', counts.down, 'down'], ['등락 미확인', counts.missing, '']].forEach(([label, value, cls]) => {
    const card = node('div', 'stat-card');
    card.append(node('span', 'stat-label', label), node('strong', `stat-value ${cls}`, value), node('span', 'stat-unit', '개'));
    $('statGrid').append(card);
  });
  const sourceName = data.source?.name || '출처 미확인';
  $('snapshotInfo').textContent = `${data.as_of_date ? `기준일 ${data.as_of_date}` : '기준일 미확인'} · 출처: ${sourceName} · 실시간 시세 아님`;
  $('selectionDescription').textContent = data.selection?.description || '선정 기준 미제공';
  $('sourceInfo').textContent = `출처: ${sourceName}`;
  $('generatedInfo').textContent = `생성 시각: ${data.generated_at || '미확인'}`;
  if (stocks.length !== 100 || !data.as_of_date) {
    $('dataWarning').hidden = false;
    $('dataWarning').textContent = `${stocks.length !== 100 ? `커버리지 ${stocks.length}/100개. 완전한 Top 100 데이터가 아닙니다. ` : ''}${!data.as_of_date ? '공통 기준일이 확인되지 않았습니다. 개별 시세 기준일을 확인하세요.' : ''}`;
  }
  function stockRow(stock) {
    const row = node('article', 'rank-row');
    row.dataset.ticker = stock.ticker;
    row.setAttribute('aria-label', `${stock.ticker} ${stock.name || stock.name_en || ''}`);
    const nameGroup = node('div', 'rr-name-group');
    const label = stock.name || stock.name_en || stock.ticker;
    const detail = typeof stock.detail_page === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]*\.html$/.test(stock.detail_page) ? stock.detail_page : null;
    if (detail) {
      const link = node('a', 'rr-name', label);
      link.href = detail;
      nameGroup.append(link);
    } else {
      nameGroup.append(node('span', 'rr-name', label));
    }
    if (stock.name_en && stock.name_en !== stock.name) nameGroup.append(node('span', 'rr-english', stock.name_en));
    nameGroup.append(node('span', 'rr-meta', `${stock.ticker} · ${sector(stock)}${stock.country ? ` · ${stock.country}` : ''}`));
    if (!detail) nameGroup.append(node('span', 'detail-unavailable', '상세 준비 중'));
    const price = node('div', 'rr-price');
    price.append(node('strong', '', money(stock.price_usd)), node('span', `rr-change ${direction(stock.change_pct)}`, change(stock.change_pct)),
      node('span', 'rr-date', stock.quote_date || '기준일 미확인'));
    const cap = node('div', 'rr-cap', money(stock.market_cap_usd, true));
    cap.title = `시가총액 USD: ${money(stock.market_cap_usd)}`;
    const iv = node('div', 'rr-iv');
    const value = stock.intrinsic;
    if (value && value.status === 'ok' && finite(value.low) && finite(value.high) && finite(stock.price_usd)) {
      const px = stock.price_usd;
      const [label, cls, note] = px < value.low ? ['저평가', 'iv-under', `하단 -${Math.round((1 - px / value.low) * 100)}%`] :
        px <= value.high ? ['범위 안', 'iv-fair', `하단에서 ${Math.round((px - value.low) / (value.high - value.low) * 100)}%`] :
        ['고평가', 'iv-over', `상단 +${Math.round((px / value.high - 1) * 100)}%`];
      iv.append(node('strong', cls, `${label} ${stock.iv_score.toFixed(0)}점`), node('span', 'rr-iv-note', note));
      iv.title = `내재가치 ${money(value.low)} ~ ${money(value.high)} (상세페이지 내재가치 평가)`;
    } else if (value && (value.status === 'hold' || value.status === 'error')) {
      iv.append(node('span', 'rr-iv-note', value.status === 'hold' ? '평가 보류' : '계산 불가'));
      iv.title = value.status === 'hold' ? '적자·고성장 단계라 이익 기반 내재가치를 계산하지 않음' : '재무 이력 부족·자본잠식 등으로 계산 불가';
    } else {
      iv.append(node('span', 'rr-iv-note', '—'));
    }
    const favorite = favorites.has(stock.ticker);
    const star = node('button', 'star-btn', favorite ? '★' : '☆');
    star.type = 'button';
    star.setAttribute('aria-pressed', String(favorite));
    star.setAttribute('aria-label', `${stock.ticker} 즐겨찾기 ${favorite ? '해제' : '추가'}`);
    star.addEventListener('click', () => {
      if (favorites.has(stock.ticker)) favorites.delete(stock.ticker); else favorites.add(stock.ticker);
      saveFavorites();
      updateFavoriteCount();
      renderList();
      [...document.querySelectorAll('.rank-row')].find((item) => item.dataset.ticker === stock.ticker)?.querySelector('.star-btn')?.focus();
    });
    const shownRank = view === 'iv' ? (finite(stock.iv_rank) ? stock.iv_rank : '—') : (finite(stock.rank) ? stock.rank : '—');
    row.append(node('span', 'rr-rank', shownRank), nameGroup, price, cap, iv, star);
    return row;
  }
  function renderList() {
    const query = $('stockSearchInput').value.trim().toLocaleLowerCase('ko-KR');
    const selectedSector = $('sectorFilter').value;
    const changeSign = $('changeOrder').value === 'asc' ? 1 : -1;
    const list = [...(universe === 'extras' ? extras : stocks)].filter((stock) => !query || [stock.ticker, stock.name, stock.name_en, ...(Array.isArray(stock.aliases) ? stock.aliases : [])]
      .some((term) => typeof term === 'string' && term.toLocaleLowerCase('ko-KR').includes(query)))
      .filter((stock) => view !== 'sector' || !selectedSector || sector(stock) === selectedSector)
      .filter((stock) => !$('favOnlyCheckbox').checked || favorites.has(stock.ticker))
      .sort((a, b) => {
        if (view === 'sector') return sector(a).localeCompare(sector(b), 'ko') || rank(a) - rank(b);
        if (view === 'iv') return (a.iv_rank || Infinity) - (b.iv_rank || Infinity) || rank(a) - rank(b);
        if (view === 'change') {
          const known = Number(finite(b.change_pct)) - Number(finite(a.change_pct));
          return known || (finite(a.change_pct) ? changeSign * (a.change_pct - b.change_pct) : 0) || rank(a) - rank(b);
        }
        return rank(a) - rank(b);
      });
    const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    page = Math.min(page, pages);
    const rows = [];
    const visibleSectorCounts = new Map();
    list.forEach((stock) => visibleSectorCounts.set(sector(stock), (visibleSectorCounts.get(sector(stock)) || 0) + 1));
    let lastSector;
    list.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).forEach((stock) => {
      if (view === 'sector' && sector(stock) !== lastSector) {
        lastSector = sector(stock);
        rows.push(node('h3', 'sector-heading', `${lastSector} · ${visibleSectorCounts.get(lastSector)}개`));
      }
      rows.push(stockRow(stock));
    });
    const emptyMessage = query ? '검색 결과가 없습니다.' : $('favOnlyCheckbox').checked ? '즐겨찾기한 종목이 없습니다. ☆ 버튼으로 추가하세요.' :
      universe === 'extras' ? '표시할 기존 테마 종목이 없습니다.' : '표시할 종목 데이터가 없습니다.';
    $('stockArea').replaceChildren(...(rows.length ? rows : [node('p', 'empty-state', emptyMessage)]));
    $('resultCount').textContent = `${list.length}개 기업 · ${page}/${pages} 페이지 · 10개씩 표시 · 전체 보합 ${counts.flat}개`;
    $('pagination').replaceChildren();
    function pageButton(label, target, ariaLabel) {
      const button = node('button', '', label);
      button.type = 'button';
      button.setAttribute('aria-label', ariaLabel);
      button.disabled = target < 1 || target > pages;
      if (target === page && /^\d+$/.test(label)) button.setAttribute('aria-current', 'page');
      button.addEventListener('click', () => {
        page = target;
        renderList();
        $('pagination').querySelector('[aria-current="page"]')?.focus();
      });
      $('pagination').append(button);
    }
    pageButton('이전', page - 1, '이전 페이지');
    for (let i = 1; i <= pages; i++) pageButton(String(i), i, `${i} 페이지`);
    pageButton('다음', page + 1, '다음 페이지');
  }
  $('stockSearchInput').addEventListener('input', () => { page = 1; renderList(); });
  document.querySelectorAll('.view-btn').forEach((button) => button.addEventListener('click', () => {
    view = button.dataset.view;
    page = 1;
    document.querySelectorAll('.view-btn').forEach((item) => {
      item.classList.toggle('active', item === button);
      item.setAttribute('aria-pressed', String(item === button));
    });
    $('sectorControl').hidden = view !== 'sector';
    $('changeControl').hidden = view !== 'change';
    renderList();
  }));
  ['sectorFilter', 'changeOrder', 'favOnlyCheckbox'].forEach((id) => $(id).addEventListener('change', () => { page = 1; renderList(); }));
  $('universeFilter').addEventListener('change', () => {
    universe = $('universeFilter').value;
    fillSectorOptions(universe === 'extras' ? extras : stocks);
    page = 1;
    renderList();
  });
  const sideRow = (label, value, cls = '') => {
    const row = node('div', 'side-row');
    row.append(node('span', '', label), node('strong', cls, value));
    return row;
  };
  const known = stocks.filter((stock) => finite(stock.change_pct));
  const gainer = [...known].sort((a, b) => b.change_pct - a.change_pct)[0];
  const loser = [...known].sort((a, b) => a.change_pct - b.change_pct)[0];
  $('marketMovers').replaceChildren(...(known.length ? [
    sideRow(`최대 상승 · ${gainer.ticker}`, change(gainer.change_pct), direction(gainer.change_pct)),
    sideRow(`최대 하락 · ${loser.ticker}`, change(loser.change_pct), direction(loser.change_pct))
  ] : [node('p', 'muted', '등락률 데이터가 없습니다.')]));
  $('sectorSummary').replaceChildren(...([...sectorCounts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko')).slice(0, 6)
    .map(([name, count]) => sideRow(name, `${count}개`))));
  if (!sectorCounts.size) $('sectorSummary').append(node('p', 'muted', '업종 데이터가 없습니다.'));
  renderList();
})();
