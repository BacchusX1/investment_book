/* =========================================================================
   Portfolio – front-end
   Plain JS, no build step. Sections:
   state · utils · api · router · theme/shell · modals · toasts · data ·
   renderers · drawer · charts · forms · actions · init
   ========================================================================= */
'use strict';

// ============== State ==============
let portfolioData = [];
let assetsData = [];
let watchlistData = [];
let transactionsData = [];
let dividendsData = [];          // calculated payouts (auto), from /api/dividends
let incomeSummary = null;
let settingsData = { dividend_tax_rate: 27.5 };
let popularAssets = [];
let dataLoaded = false;

const sortState = {};                 // tableId -> { key, asc }
const TX_PAGE_SIZE = 25;
let txCurrentPage = 1;
let txTypeFilter = '';
let assetTypeFilter = '';
let drawerSymbol = null;
let drawerRange = '1y';

const RANGES = [['1d', '1D'], ['1w', '1W'], ['1m', '1M'], ['1y', '1Y']];
const RANGE_TEXT = { '1d': 'last trading day', '1w': 'past week', '1m': 'past month', '1y': 'past year' };
const SOURCE_TEXT = { yahoo: 'Yahoo Finance', coingecko: 'CoinGecko', local: 'Recorded prices' };

const TYPE_ORDER = ['stock', 'crypto', 'etf', 'bond', 'commodity'];   // = categorical slot order
const TYPE_LABEL = { stock: 'Stock', etf: 'ETF', crypto: 'Crypto', bond: 'Bond', commodity: 'Commodity' };
const TX_TYPES = ['buy', 'sell', 'dividend', 'fee'];   // dividend rows are automatic, see dividendRows()

const PAGES = {
    overview: 'Overview',
    assets: 'Assets',
    transactions: 'Transactions',
    watchlist: 'Watchlist'
};

// ============== Utils ==============
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
const esc = escapeHtml;
function enc(s) { return encodeURIComponent(s); }

function icon(name, cls) {
    return '<svg class="icon' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#i-' + name + '"/></svg>';
}

const eurFormat = new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' });
const eurSigned = new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR', signDisplay: 'exceptZero' });
const pctSigned = new Intl.NumberFormat('de-DE', { style: 'percent', maximumFractionDigits: 1, minimumFractionDigits: 1, signDisplay: 'exceptZero' });
const pctPlain = new Intl.NumberFormat('de-DE', { style: 'percent', maximumFractionDigits: 1, minimumFractionDigits: 1 });

function formatCurrency(value) { return eurFormat.format(value || 0); }
function formatSigned(value) { return eurSigned.format(value || 0); }
function formatPct(value) { return pctSigned.format((value || 0) / 100); }
// Prices can be tiny (e.g. SHIB): keep significant digits instead of rounding to cents
function formatPrice(value) {
    if (!value) return formatCurrency(0);
    if (Math.abs(value) >= 1) return formatCurrency(value);
    return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR', maximumSignificantDigits: 4 }).format(value);
}
function roundPrice(value) {
    return Math.abs(value) >= 1 ? Number(value.toFixed(4)) : Number(value.toPrecision(6));
}
function formatNumber(value) {
    if (value === undefined || value === null) return '0';
    if (value !== 0 && Math.abs(value) < 0.0001) return value.toFixed(8);
    if (value !== 0 && Math.abs(value) < 1) return value.toFixed(6).replace(/0+$/, '').replace('.', ',');
    return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 4 }).format(value);
}
// SQLite CURRENT_TIMESTAMP is UTC without a zone marker ("2026-01-31 12:00:00")
function parseDate(dateStr) {
    if (!dateStr) return null;
    let s = String(dateStr);
    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$/.test(s)) s = s.replace(' ', 'T') + 'Z';
    else if (/^\d{4}-\d{2}-\d{2}$/.test(s)) s = s + 'T00:00:00';
    const d = new Date(s);
    return isNaN(d) ? null : d;
}
function formatDate(dateStr) {
    const d = parseDate(dateStr);
    return d ? d.toLocaleDateString('de-DE', { year: 'numeric', month: '2-digit', day: '2-digit' }) : '–';
}
function formatDateTime(dateStr) {
    const d = parseDate(dateStr);
    return d ? d.toLocaleString('de-DE', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '–';
}
function relativeTime(dateStr) {
    const d = parseDate(dateStr);
    if (!d) return 'never';
    const mins = Math.round((Date.now() - d.getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return mins + ' min ago';
    const hrs = Math.round(mins / 60);
    if (hrs < 24) return hrs + ' h ago';
    const days = Math.round(hrs / 24);
    return days < 30 ? days + ' d ago' : formatDate(dateStr);
}
function todayIso() {
    const d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function initials(symbol) {
    return String(symbol || '').replace(/[^A-Za-z0-9]/g, '').slice(0, 3).toUpperCase() || '?';
}
function plural(n, word, many) { return n + ' ' + (n === 1 ? word : (many || word + 's')); }

// ============== API ==============
// Every call goes through here so network / HTTP errors surface as a readable message.
async function api(url, options) {
    options = options || {};
    if (options.body && typeof options.body !== 'string') {
        options.headers = Object.assign({ 'Content-Type': 'application/json' }, options.headers || {});
        options.body = JSON.stringify(options.body);
    }
    let res, data;
    try { res = await fetch(url, options); }
    catch (e) { return { success: false, error: 'Server not reachable. Is the app still running?' }; }
    try { data = await res.json(); }
    catch (e) { return { success: false, error: 'Unexpected server response (HTTP ' + res.status + ')' }; }
    if (!res.ok && data.success !== false) data.success = false;
    return data;
}

// ============== Router ==============
function currentPage() {
    const page = (location.hash || '').replace(/^#\/?/, '');
    return PAGES[page] ? page : 'overview';
}

function showPage(page) {
    $$('.nav-link').forEach(a => {
        if (a.dataset.page === page) a.setAttribute('aria-current', 'page');
        else a.removeAttribute('aria-current');
    });
    $$('.page').forEach(s => s.classList.toggle('active', s.id === 'page-' + page));
    $$('[data-show-on]').forEach(el => { el.hidden = !el.dataset.showOn.split(' ').includes(page); });
    $('#page-title').textContent = PAGES[page];
    document.title = PAGES[page] + ' · Portfolio';
    updatePageSub();
    closeSidebar();
}

function switchPage(page) {
    if (currentPage() === page) showPage(page);
    else location.hash = '#/' + page;
}

function updatePageSub() {
    const page = currentPage();
    let text = '';
    if (!dataLoaded) text = 'Loading…';
    else if (page === 'overview') {
        const latest = assetsData.map(a => a.last_updated).filter(Boolean).sort().pop();
        text = plural(portfolioData.length, 'position') + (latest ? ' · prices updated ' + relativeTime(latest) : '');
    } else if (page === 'assets') text = plural(assetsData.length, 'asset');
    else if (page === 'transactions') text = plural(transactionsData.length, 'transaction') + (dividendsData.length ? ' · ' + plural(dividendsData.length, 'dividend') : '');
    else if (page === 'watchlist') text = plural(watchlistData.length, 'watched asset');
    $('#page-sub').textContent = text;
}

// ============== Theme & shell ==============
function applyThemeButton() {
    const dark = document.documentElement.dataset.theme !== 'light';
    $('#btn-theme').innerHTML = icon(dark ? 'sun' : 'moon') + '<span>' + (dark ? 'Light mode' : 'Dark mode') + '</span>';
}
function toggleTheme() {
    const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('theme', next);
    applyThemeButton();
}

function openSidebar() {
    $('#sidebar').classList.add('open');
    $('#sidebar-backdrop').classList.add('open');
    $('#btn-menu').setAttribute('aria-expanded', 'true');
}
function closeSidebar() {
    $('#sidebar').classList.remove('open');
    $('#sidebar-backdrop').classList.remove('open');
    $('#btn-menu').setAttribute('aria-expanded', 'false');
}

// ============== Modals ==============
const focusStack = [];
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([type=hidden]):not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function openModal(id) {
    const el = document.getElementById(id);
    if (el.classList.contains('open')) return;
    focusStack.push(document.activeElement);
    el.classList.add('open');
    const first = $('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea', el) || $(FOCUSABLE, el);
    if (first) setTimeout(() => first.focus(), 30);
}
function closeModal(id) {
    const el = document.getElementById(id);
    if (!el.classList.contains('open')) return;
    el.classList.remove('open');
    const prev = focusStack.pop();
    if (prev && document.contains(prev)) prev.focus();
}
function topmostLayer() {
    const modals = $$('.modal-backdrop.open');
    if (modals.length) return modals[modals.length - 1];
    if ($('#drawer').classList.contains('open')) return $('#drawer');
    return null;
}

function initModals() {
    $$('.modal-backdrop').forEach(backdrop => {
        backdrop.addEventListener('mousedown', e => { if (e.target === backdrop && backdrop.id !== 'confirm-modal') closeModal(backdrop.id); });
        $$('[data-close]', backdrop).forEach(btn => btn.addEventListener('click', () => closeModal(backdrop.id)));
    });

    document.addEventListener('keydown', e => {
        const layer = topmostLayer();
        if (e.key === 'Escape') {
            if (!$('#asset-search-list').hidden) return;         // combobox handles its own Escape
            if (layer && layer.id === 'drawer') closeDrawer();
            else if (layer && layer.id === 'confirm-modal') resolveConfirm(false);
            else if (layer) closeModal(layer.id);
            else closeSidebar();
            return;
        }
        if (e.key === 'Tab' && layer) {                           // keep focus inside the open dialog
            const items = $$(FOCUSABLE, layer).filter(el => el.offsetParent !== null || el === document.activeElement);
            if (!items.length) return;
            const first = items[0], last = items[items.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        }
    });
}

// Promise-based confirm dialog (replaces window.confirm)
let confirmResolver = null;
function confirmDialog(title, text, okLabel) {
    $('#confirm-title').textContent = title;
    $('#confirm-text').textContent = text;
    $('#confirm-ok').textContent = okLabel || 'Delete';
    openModal('confirm-modal');
    setTimeout(() => $('#confirm-cancel').focus(), 40);
    return new Promise(resolve => { confirmResolver = resolve; });
}
function resolveConfirm(value) {
    closeModal('confirm-modal');
    if (confirmResolver) { const r = confirmResolver; confirmResolver = null; r(value); }
}

// Disable a form's submit button while its request runs (prevents double submits)
async function withBusy(formId, fn) {
    const btn = $('#' + formId + ' [type=submit]');
    if (btn && btn.disabled) return;
    if (btn) btn.disabled = true;
    try { await fn(); } finally { if (btn) btn.disabled = false; }
}

// ============== Toasts ==============
function showToast(message, type) {
    type = type || 'info';
    const icons = { success: 'circle-check', error: 'circle-alert', info: 'info' };
    const toast = document.createElement('div');
    toast.className = 'toast ' + type;
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.innerHTML = icon(icons[type] || 'info') + '<span>' + esc(message) + '</span>' +
        '<button type="button" class="icon-btn" aria-label="Dismiss">' + icon('x') + '</button>';
    const remove = () => { toast.classList.add('leaving'); setTimeout(() => toast.remove(), 160); };
    toast.querySelector('button').addEventListener('click', remove);
    const container = $('#toast-container');
    container.appendChild(toast);
    while (container.children.length > 4) container.firstElementChild.remove();
    setTimeout(remove, type === 'error' ? 7000 : 4000);
}

// ============== Data loading ==============
async function loadAllData() {
    await Promise.all([loadPortfolio(), loadAssets(), loadWatchlist(), loadTransactions(), loadDividends(), loadSettings(), loadPopularAssets()]);
    dataLoaded = true;
    renderAll();
    preloadHistories();
}

// ============== Price history (market data) ==============
// Client cache in front of /api/assets/<symbol>/history; the server caches too.
const historyCache = new Map();          // 'SYM|range' -> { at, data } or { promise }
const HISTORY_CLIENT_TTL = 10 * 60 * 1000;

function loadHistory(symbol, range) {
    const key = symbol + '|' + range;
    const hit = historyCache.get(key);
    if (hit && hit.data && Date.now() - hit.at < HISTORY_CLIENT_TTL) return Promise.resolve(hit.data);
    if (hit && hit.promise) return hit.promise;
    const promise = api('/api/assets/' + enc(symbol) + '/history?range=' + range).then(res => {
        if (res.success) historyCache.set(key, { at: Date.now(), data: res.data });
        else historyCache.delete(key);
        return res.success ? res.data : null;
    });
    historyCache.set(key, { promise });
    return promise;
}
function cachedHistory(symbol, range) {
    const hit = historyCache.get(symbol + '|' + range);
    return hit && hit.data ? hit.data : null;
}

// Load the 1-year history of every held position in the background (3 at a time)
let preloadRun = 0;
async function preloadHistories() {
    const run = ++preloadRun;
    const queue = portfolioData.map(p => p.symbol).filter(sym => !cachedHistory(sym, '1y'));
    const worker = async () => {
        while (queue.length && run === preloadRun) {
            const sym = queue.shift();
            await loadHistory(sym, '1y');
            if (run === preloadRun) renderSparkCell(sym);
        }
    };
    await Promise.all([worker(), worker(), worker()]);
}

function periodChange(points) {
    if (!points || points.length < 2 || !points[0][1]) return null;
    return (points[points.length - 1][1] - points[0][1]) / points[0][1] * 100;
}

function sparklineHtml(symbol) {
    const hist = cachedHistory(symbol, '1y');
    if (!hist) return '<span class="spark"><span class="skeleton"></span></span>';
    const pts = hist.points;
    const change = periodChange(pts);
    if (change === null) return '<span class="muted">–</span>';
    const W = 96, H = 28, vs = pts.map(p => p[1]);
    const min = Math.min(...vs), max = Math.max(...vs), t0 = pts[0][0], t1 = pts[pts.length - 1][0];
    const d = pts.map((p, i) => (i ? 'L' : 'M') + ((p[0] - t0) / (t1 - t0 || 1) * W).toFixed(1) + ' ' +
        (max === min ? H / 2 : 2 + (1 - (p[1] - min) / (max - min)) * (H - 4)).toFixed(1)).join(' ');
    const label = '1 year: ' + formatPct(change);
    return '<span class="spark ' + (change >= 0 ? 'pos' : 'neg') + '" role="img" aria-label="' + esc(label) + '" title="' + esc(label) + '">' +
           '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none"><path d="' + d + '"/></svg></span>';
}

function renderSparkCell(symbol) {
    $$('#portfolio-table td[data-spark]').forEach(td => { if (td.dataset.spark === symbol) td.innerHTML = sparklineHtml(symbol); });
}

async function loadPortfolio() {
    const data = await api('/api/portfolio');
    if (data.success) portfolioData = data.data;
    else showToast('Could not load portfolio: ' + (data.error || ''), 'error');
}
async function loadAssets() {
    const data = await api('/api/assets');
    if (data.success) assetsData = data.data;
    else showToast('Could not load assets: ' + (data.error || ''), 'error');
}
async function loadWatchlist() {
    const data = await api('/api/watchlist');
    if (data.success) watchlistData = data.data;
    else showToast('Could not load watchlist: ' + (data.error || ''), 'error');
}
async function loadTransactions() {
    const data = await api('/api/transactions');
    if (data.success) transactionsData = data.data;
    else showToast('Could not load transactions: ' + (data.error || ''), 'error');
}
async function loadDividends() {
    const data = await api('/api/dividends');
    if (data.success) { dividendsData = data.data.payouts; incomeSummary = data.data.summary; }
    else showToast('Could not load dividends: ' + (data.error || ''), 'error');
}
async function loadSettings() {
    const data = await api('/api/settings');
    if (data.success) settingsData = data.data;
}

// Dividend payouts shaped like transactions (read-only, marked auto) for lists and tables
function dividendRows(symbol) {
    return dividendsData.filter(d => !symbol || d.asset_symbol === symbol).map(d => ({
        auto: true, id: 'div-' + d.asset_symbol + '-' + d.ex_date,
        asset_symbol: d.asset_symbol, transaction_type: 'dividend', transaction_date: d.ex_date,
        amount: d.shares, price_per_unit: d.shares ? d.gross_eur / d.shares : 0,
        total_value: d.gross_eur, fees: d.tax_eur, net: d.net_eur,
        amount_per_share: d.amount_per_share, currency: d.currency, platform: '', notes: ''
    }));
}
function allTransactionRows() { return transactionsData.concat(dividendRows()); }
function perShareText(row) {
    // Payout in its own currency (pence shown as GBp), e.g. "0,27 USD"
    return formatNumber(row.amount_per_share) + ' ' + (row.currency || 'EUR');
}
async function loadPopularAssets() {
    if (popularAssets.length) return;          // static list, load once
    const data = await api('/api/popular-assets');
    if (data.success) popularAssets = data.data;
}

async function loadDatabases() {
    const data = await api('/api/databases');
    if (!data.success) { showToast('Could not list databases: ' + (data.error || ''), 'error'); return; }
    const select = $('#database-select');
    select.innerHTML = data.data.map(db =>
        '<option value="' + esc(db.path) + '"' + (db.is_current ? ' selected' : '') + '>' + esc(db.name.replace(/\.db$/, '')) + '</option>').join('');
}

// ============== Rendering ==============
function renderAll() {
    renderKpis();
    renderMissingCallout();
    renderAllocation();
    renderPerformance();
    renderPortfolioTable();
    renderAssetsTable();
    renderTransactionsTable();
    renderWatchlistTable();
    renderChips();
    updateAssetDropdowns();
    updateTxFilterDropdown();
    $('#count-assets').textContent = assetsData.length;
    $('#count-transactions').textContent = transactionsData.length;
    $('#count-watchlist').textContent = watchlistData.length;
    updatePageSub();
    if (drawerSymbol) renderDrawer(drawerSymbol);
}

function renderSkeletons() {
    $$('table tbody').forEach(tbody => {
        const cols = tbody.closest('table').querySelectorAll('thead th').length;
        let row = '<tr>';
        for (let i = 0; i < cols; i++) row += '<td><span class="skeleton" style="width:' + (i === 0 ? 70 : 50) + '%"></span></td>';
        tbody.innerHTML = (row + '</tr>').repeat(3);
    });
}

function deltaHtml(abs, pct, pill) {
    const cls = abs > 0 ? 'pos' : abs < 0 ? 'neg' : 'muted';
    const ic = abs > 0 ? icon('trending-up') : abs < 0 ? icon('trending-down') : '';
    return '<span class="delta ' + cls + (pill ? ' delta-pill' : '') + '">' + ic + (pct !== null ? formatPct(pct) : formatSigned(abs)) + '</span>';
}

function renderKpis() {
    let value = 0, invested = 0, pnl = 0, income = 0;
    portfolioData.forEach(a => {
        value += a.current_value || 0;
        invested += a.total_invested || 0;
        pnl += a.profit_loss || 0;
    });
    const pct = invested > 0 ? pnl / invested * 100 : 0;

    $('#kpi-value').textContent = formatCurrency(value);
    $('#kpi-value-sub').textContent = plural(portfolioData.length, 'position');
    $('#kpi-invested').textContent = formatCurrency(invested);

    const ret = $('#kpi-return');
    ret.textContent = formatSigned(pnl);
    ret.className = 'kpi-value num ' + (pnl > 0 ? 'pos' : pnl < 0 ? 'neg' : '');
    $('#kpi-return-icon').setAttribute('href', pnl < 0 ? '#i-trending-down' : '#i-trending-up');
    $('#kpi-return-sub').innerHTML = invested > 0 ? deltaHtml(pnl, pct, true) + ' on invested' : 'No investments yet';

    if (incomeSummary) income = incomeSummary.dividends_net - incomeSummary.fees;   // incl. closed positions
    $('#kpi-income').textContent = formatSigned(income);
    $('#kpi-income-sub').textContent = incomeSummary && (incomeSummary.dividends_gross || incomeSummary.fees)
        ? 'Dividends after ' + formatNumber(incomeSummary.tax_rate) + ' % tax' + (incomeSummary.fees ? ', minus fees' : '')
        : 'Automatic dividends after tax';
}

function renderMissingCallout() {
    const missing = portfolioData.filter(a => !a.has_price);
    const box = $('#missing-callout');
    box.hidden = missing.length === 0;
    if (!missing.length) return;
    $('#missing-text').innerHTML = '<strong>' + plural(missing.length, 'position') + ' without a price</strong> – value and return are incomplete. ' +
        missing.map(a => '<a href="#" data-action="open-drawer" data-symbol="' + esc(a.symbol) + '">' + esc(a.symbol) + '</a>').join(', ') +
        '. Refresh prices or set them manually.';
}

function emptyState(iconName, title, text, buttonHtml) {
    return '<div class="empty"><div class="empty-icon">' + icon(iconName, 'icon-lg') + '</div><h3>' + title + '</h3><p>' + text + '</p>' + (buttonHtml || '') + '</div>';
}
function emptyRow(tableId, html) {
    const cols = document.querySelector('#' + tableId + ' thead tr').children.length;
    return '<tr><td class="empty-cell" colspan="' + cols + '">' + html + '</td></tr>';
}
const BTN_ADD_ASSET = '<button type="button" class="btn btn-primary" data-action="open-add-asset">' + icon('plus') + 'Add asset</button>';
const BTN_ADD_TX = '<button type="button" class="btn btn-primary" data-action="open-add-tx">' + icon('plus') + 'Add transaction</button>';

// ---- Allocation (stacked bar + labelled legend: labels are the relief for low-contrast hues) ----
function renderAllocation() {
    const root = $('#allocation');
    const totals = {};
    let total = 0;
    portfolioData.forEach(a => {
        if (!a.has_price) return;
        totals[a.asset_type] = (totals[a.asset_type] || 0) + a.current_value;
        total += a.current_value;
    });
    const types = TYPE_ORDER.filter(t => totals[t] > 0);
    if (!types.length || total <= 0) {
        root.innerHTML = emptyState('chart-pie', 'Nothing to allocate yet', 'Your mix of stocks, ETFs and crypto shows up here.');
        return;
    }
    let bar = '<div class="alloc-bar" role="img" aria-label="Allocation: ' +
        types.map(t => TYPE_LABEL[t] + ' ' + pctPlain.format(totals[t] / total)).join(', ') + '">';
    types.forEach(t => {
        bar += '<div class="alloc-seg t-' + t + '" style="flex:' + totals[t] + ';background:var(--c)" data-tip="' +
            esc('<strong>' + TYPE_LABEL[t] + '</strong> · ' + formatCurrency(totals[t]) + ' · ' + pctPlain.format(totals[t] / total)) + '"></div>';
    });
    bar += '</div>';
    const rows = types.slice().sort((a, b) => totals[b] - totals[a]).map(t =>
        '<li class="t-' + t + '"><span class="legend-dot" style="background:var(--c)"></span>' +
        '<span class="legend-name">' + TYPE_LABEL[t] + '</span>' +
        '<span class="legend-val num">' + formatCurrency(totals[t]) + '</span>' +
        '<span class="legend-pct num">' + pctPlain.format(totals[t] / total) + '</span></li>').join('');
    root.innerHTML = bar + '<ul class="legend">' + rows + '</ul><div class="tooltip" hidden></div>';
}

// ---- Return by position (diverging bars around zero, sign + label so colour is never alone) ----
function renderPerformance() {
    const root = $('#performance');
    const priced = portfolioData.filter(a => a.has_price);
    if (!priced.length) {
        root.innerHTML = emptyState('chart-no-axes-column', 'No returns yet', 'Record a buy to see how each position performs.');
        return;
    }
    const MAX = 8;
    const top = priced.slice().sort((a, b) => b.current_value - a.current_value).slice(0, MAX)
                      .sort((a, b) => b.profit_loss_percent - a.profit_loss_percent);
    const maxAbs = Math.max(1, ...top.map(a => Math.abs(a.profit_loss_percent)));
    const rows = top.map(a => {
        const p = a.profit_loss_percent;
        const width = Math.abs(p) / maxAbs * 50;
        const cls = p >= 0 ? 'pos' : 'neg';
        return '<li class="bar-row" data-action="open-drawer" data-symbol="' + esc(a.symbol) + '" data-tip="' +
            esc('<strong>' + a.symbol + '</strong> · ' + formatSigned(a.profit_loss) + ' (' + formatPct(p) + ')') + '">' +
            '<span class="bar-label" title="' + esc(a.name) + '">' + esc(a.symbol) + '</span>' +
            '<span class="bar-track"><span class="bar-fill ' + cls + '" style="width:' + width.toFixed(2) + '%"></span></span>' +
            '<span class="bar-value num ' + cls + '">' + formatPct(p) + '</span></li>';
    }).join('');
    const more = priced.length > MAX ? '<p class="bars-note">Showing the ' + MAX + ' largest of ' + priced.length + ' positions.</p>' : '';
    root.innerHTML = '<ul class="bars">' + rows + '</ul>' + more + '<div class="tooltip" hidden></div>';
}

// Shared hover tooltip for [data-tip] marks inside a .chart container
function initChartTooltips() {
    document.addEventListener('mousemove', e => {
        const mark = e.target.closest('[data-tip]');
        $$('.chart > .tooltip').forEach(t => { if (!mark || !t.parentElement.contains(mark)) t.hidden = true; });
        if (!mark) return;
        const chart = mark.closest('.chart');
        const tip = chart && chart.querySelector(':scope > .tooltip');
        if (!tip) return;
        const box = chart.getBoundingClientRect();
        tip.innerHTML = mark.dataset.tip;
        tip.style.left = (e.clientX - box.left) + 'px';
        tip.style.top = (e.clientY - box.top) + 'px';
        tip.hidden = false;
    });
}

// ---- Tables ----
function assetCell(a) {
    return '<div class="asset t-' + esc(a.asset_type) + '"><div class="avatar" aria-hidden="true">' + esc(initials(a.symbol)) + '</div>' +
           '<div style="min-width:0"><div class="asset-name">' + esc(a.name) + '</div><div class="asset-sym">' + esc(a.symbol) + '</div></div></div>';
}
function typeTag(type) {
    return '<span class="type-tag t-' + esc(type) + '">' + esc(TYPE_LABEL[type] || type) + '</span>';
}
function priceCell(price) {
    return price > 0 ? formatPrice(price) : '<span class="badge-missing">' + icon('circle-alert') + 'No price</span>';
}
function actionBtn(action, iconName, label, attrs, extraCls) {
    let data = '';
    Object.keys(attrs).forEach(k => { data += ' data-' + k + '="' + esc(attrs[k]) + '"'; });
    return '<button type="button" class="icon-btn' + (extraCls ? ' ' + extraCls : '') + '" data-action="' + action + '"' + data +
           ' title="' + esc(label) + '" aria-label="' + esc(label) + '">' + icon(iconName) + '</button>';
}
function clickableRow(symbol, label) {
    return '<tr class="clickable" tabindex="0" data-action="open-drawer" data-symbol="' + esc(symbol) + '" aria-label="' + esc(label) + '">';
}

function initTableSorting() {
    $$('th[data-sort]').forEach(th => {
        th.innerHTML = '<button type="button" class="th-sort">' + th.innerHTML + icon('chevrons-up-down') + '</button>';
        th.querySelector('button').addEventListener('click', () => {
            const table = th.closest('table');
            const key = th.dataset.sort;
            const st = sortState[table.id] || (sortState[table.id] = { key: null, asc: true });
            if (st.key === key) st.asc = !st.asc;
            else { st.key = key; st.asc = !th.classList.contains('r'); }   // numbers: largest first
            $$('th', table).forEach(h => {
                h.removeAttribute('aria-sort');
                const u = h.querySelector('.th-sort use');
                if (u) u.setAttribute('href', '#i-chevrons-up-down');
            });
            th.setAttribute('aria-sort', st.asc ? 'ascending' : 'descending');
            th.querySelector('.th-sort use').setAttribute('href', st.asc ? '#i-chevron-up' : '#i-chevron-down');
            ({ 'portfolio-table': renderPortfolioTable, 'assets-table': renderAssetsTable,
               'transactions-table': renderTransactionsTable, 'watchlist-table': renderWatchlistTable })[table.id]();
        });
    });
}

function sortData(data, tableId, fallback) {
    const st = sortState[tableId];
    if (!st || !st.key) return fallback ? data.slice().sort(fallback) : data;
    return data.slice().sort((a, b) => {
        let va = a[st.key], vb = b[st.key];
        if (va == null) va = '';
        if (vb == null) vb = '';
        if (typeof va === 'number' && typeof vb === 'number') return st.asc ? va - vb : vb - va;
        return st.asc ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va));
    });
}

function renderPortfolioTable() {
    const tbody = $('#portfolio-table tbody');
    if (!portfolioData.length) {
        tbody.innerHTML = emptyRow('portfolio-table', assetsData.length
            ? emptyState('briefcase-business', 'No holdings yet', 'Record a buy transaction to start tracking a position.', BTN_ADD_TX)
            : emptyState('briefcase-business', 'Start your portfolio', 'Add an asset, then record what you bought.', BTN_ADD_ASSET));
        return;
    }
    const sorted = sortData(portfolioData, 'portfolio-table', (a, b) => b.current_value - a.current_value);
    tbody.innerHTML = sorted.map(a => {
        const attrs = { symbol: a.symbol };
        const ret = a.has_price
            ? '<div class="num ' + (a.profit_loss > 0 ? 'pos' : a.profit_loss < 0 ? 'neg' : '') + '">' + formatSigned(a.profit_loss) + '</div>' +
              '<div class="num" style="font-size:12px">' + deltaHtml(a.profit_loss, a.profit_loss_percent) + '</div>'
            : '<span class="muted">n/a</span>';
        return clickableRow(a.symbol, a.name + ' details') +
            '<td>' + assetCell(a) + '</td>' +
            '<td class="col-opt">' + typeTag(a.asset_type) + '</td>' +
            '<td class="r num col-opt-sm">' + formatNumber(a.total_amount) + '</td>' +
            '<td class="r num col-opt">' + priceCell(a.current_price) + '</td>' +
            '<td class="r col-opt" data-spark="' + esc(a.symbol) + '">' + sparklineHtml(a.symbol) + '</td>' +
            '<td class="r num"><strong>' + (a.has_price ? formatCurrency(a.current_value) : '<span class="muted">n/a</span>') + '</strong></td>' +
            '<td class="r num col-opt">' + formatCurrency(a.total_invested) + '</td>' +
            '<td class="r">' + ret + '</td>' +
            '<td class="col-opt-sm"><div class="row-actions">' + actionBtn('add-tx', 'plus', 'Add transaction for ' + a.symbol, attrs) + '</div></td></tr>';
    }).join('');
}

function renderAssetsTable() {
    const tbody = $('#assets-table tbody');
    if (!assetsData.length) {
        tbody.innerHTML = emptyRow('assets-table', emptyState('layers', 'No assets yet', 'Add a stock, ETF or coin to get started.', BTN_ADD_ASSET));
        return;
    }
    const q = $('#assets-filter').value.trim().toLowerCase();
    const filtered = assetsData.filter(a =>
        (!assetTypeFilter || a.asset_type === assetTypeFilter) &&
        (!q || a.symbol.toLowerCase().includes(q) || String(a.name).toLowerCase().includes(q)));
    if (!filtered.length) {
        tbody.innerHTML = emptyRow('assets-table', emptyState('search', 'No matching assets', 'Try another search or type filter.'));
        return;
    }
    tbody.innerHTML = sortData(filtered, 'assets-table').map(a => {
        const attrs = { symbol: a.symbol };
        return clickableRow(a.symbol, a.name + ' details') +
            '<td>' + assetCell(a) + '</td>' +
            '<td class="col-opt-sm">' + typeTag(a.asset_type) + '</td>' +
            '<td class="col-opt">' + (a.platform ? esc(a.platform) : '<span class="muted">–</span>') + '</td>' +
            '<td class="r num">' + priceCell(a.current_price) + '</td>' +
            '<td class="r col-opt muted" title="' + esc(formatDateTime(a.last_updated)) + '">' + esc(relativeTime(a.last_updated)) + '</td>' +
            '<td><div class="row-actions">' +
                actionBtn('add-tx', 'plus', 'Add transaction for ' + a.symbol, attrs) +
                actionBtn('toggle-watch', 'eye', a.in_watchlist ? 'Remove from watchlist' : 'Add to watchlist', attrs, a.in_watchlist ? 'is-on' : '') +
            '</div></td></tr>';
    }).join('');
}

function renderWatchlistTable() {
    const tbody = $('#watchlist-table tbody');
    if (!watchlistData.length) {
        tbody.innerHTML = emptyRow('watchlist-table', emptyState('eye', 'Nothing on your watchlist', 'Watch assets to follow their price without buying.',
            '<button type="button" class="btn btn-primary" data-action="open-add-watch">' + icon('plus') + 'Add to watchlist</button>'));
        return;
    }
    tbody.innerHTML = sortData(watchlistData, 'watchlist-table').map(a => {
        const attrs = { symbol: a.symbol };
        return clickableRow(a.symbol, a.name + ' details') +
            '<td>' + assetCell(a) + '</td>' +
            '<td class="col-opt-sm">' + typeTag(a.asset_type) + '</td>' +
            '<td class="r num">' + priceCell(a.current_price) + '</td>' +
            '<td class="r col-opt muted" title="' + esc(formatDateTime(a.last_updated)) + '">' + esc(relativeTime(a.last_updated)) + '</td>' +
            '<td class="col-opt muted">' + esc(a.watchlist_notes || '–') + '</td>' +
            '<td><div class="row-actions">' +
                actionBtn('add-tx', 'plus', 'Add transaction for ' + a.symbol, attrs) +
                actionBtn('unwatch', 'eye-off', 'Remove ' + a.symbol + ' from watchlist', attrs) +
            '</div></td></tr>';
    }).join('');
}

function getFilteredTransactions() {
    const assetFilter = $('#tx-filter-asset').value;
    return allTransactionRows().filter(tx =>
        (!assetFilter || tx.asset_symbol === assetFilter) && (!txTypeFilter || tx.transaction_type === txTypeFilter));
}

function txTotal(tx) {
    // Cash effect: buys and fees cost money, sells and dividends bring it in
    if (tx.auto) return tx.net;
    const out = tx.transaction_type === 'buy' || tx.transaction_type === 'fee';
    return out ? -(tx.total_value + (tx.fees || 0)) : tx.total_value - (tx.fees || 0);
}

function renderTransactionsTable() {
    const tbody = $('#transactions-table tbody');
    const filtered = getFilteredTransactions();
    const allCount = transactionsData.length + dividendsData.length;
    const isFiltered = filtered.length !== allCount;
    $('#tx-summary').textContent = isFiltered
        ? filtered.length + ' of ' + plural(allCount, 'entry', 'entries')
        : 'Buys, sells and fees · dividends are added automatically';

    if (!filtered.length) {
        tbody.innerHTML = emptyRow('transactions-table', isFiltered
            ? emptyState('search', 'No matching transactions', 'Change the filters above to see more.')
            : emptyState('arrow-left-right', 'No transactions yet', 'Record your first buy to start tracking.', BTN_ADD_TX));
        $('#tx-pagination').innerHTML = '';
        return;
    }
    const sorted = sortData(filtered, 'transactions-table');
    const totalPages = Math.ceil(sorted.length / TX_PAGE_SIZE);
    if (txCurrentPage > totalPages) txCurrentPage = totalPages;
    const start = (txCurrentPage - 1) * TX_PAGE_SIZE;

    tbody.innerHTML = sorted.slice(start, start + TX_PAGE_SIZE).map(tx => {
        const asset = assetsData.find(a => a.symbol === tx.asset_symbol) || {};
        const total = txTotal(tx);
        return clickableRow(tx.asset_symbol, tx.asset_symbol + ' details') +
            '<td class="num">' + formatDate(tx.transaction_date) + '</td>' +
            '<td><span class="asset-sym" style="color:var(--text)">' + esc(tx.asset_symbol) + '</span>' +
                (asset.name ? '<div class="muted" style="font-size:12px;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(asset.name) + '</div>' : '') + '</td>' +
            '<td><span class="tx-tag ' + esc(tx.transaction_type) + '">' + esc(tx.transaction_type.charAt(0).toUpperCase() + tx.transaction_type.slice(1)) + '</span>' +
                (tx.auto ? ' <span class="tag-auto" title="Calculated from the payout per share and your holdings on the ex-date">auto</span>' : '') + '</td>' +
            '<td class="r num col-opt-sm">' + formatNumber(tx.amount) + '</td>' +
            '<td class="r num col-opt"' + (tx.auto ? ' title="' + esc(perShareText(tx)) + ' per share"' : '') + '>' + formatPrice(tx.price_per_unit) + '</td>' +
            '<td class="r num col-opt"' + (tx.auto ? ' title="Tax"' : '') + '>' + (tx.fees ? formatCurrency(tx.fees) : '<span class="muted">–</span>') + '</td>' +
            '<td class="r num"><strong class="' + (total > 0 ? 'pos' : '') + '">' + formatSigned(total) + '</strong></td>' +
            '<td class="col-opt">' + (tx.platform ? esc(tx.platform) : '<span class="muted">–</span>') +
                (tx.notes ? ' <span class="muted" title="' + esc(tx.notes) + '">' + icon('sticky-note', 'icon-sm') + '<span class="sr-only">Note: ' + esc(tx.notes) + '</span></span>' : '') + '</td>' +
            '<td><div class="row-actions">' + (tx.auto ? '' : actionBtn('delete-tx', 'trash-2', 'Delete transaction', { id: tx.id }, 'danger')) + '</div></td></tr>';
    }).join('');
    renderPagination(totalPages, sorted.length, start);
}

function renderPagination(totalPages, totalItems, start) {
    const container = $('#tx-pagination');
    if (totalPages <= 1) { container.innerHTML = ''; return; }
    let pages = '';
    const maxButtons = 5;
    let first = Math.max(1, txCurrentPage - 2);
    const last = Math.min(totalPages, first + maxButtons - 1);
    first = Math.max(1, last - maxButtons + 1);
    for (let i = first; i <= last; i++) {
        pages += '<button type="button" class="page-btn num" data-page-num="' + i + '"' + (i === txCurrentPage ? ' aria-current="page"' : '') + '>' + i + '</button>';
    }
    container.innerHTML =
        '<span class="pagination-info num">' + (start + 1) + '–' + Math.min(start + TX_PAGE_SIZE, totalItems) + ' of ' + totalItems + '</span>' +
        '<div class="pagination-pages">' +
            '<button type="button" class="page-btn" data-page-num="' + (txCurrentPage - 1) + '"' + (txCurrentPage <= 1 ? ' disabled' : '') + ' aria-label="Previous page">' + icon('chevron-left') + '</button>' +
            pages +
            '<button type="button" class="page-btn" data-page-num="' + (txCurrentPage + 1) + '"' + (txCurrentPage >= totalPages ? ' disabled' : '') + ' aria-label="Next page">' + icon('chevron-right') + '</button>' +
        '</div>';
}

function renderChips() {
    const types = TYPE_ORDER.filter(t => assetsData.some(a => a.asset_type === t));
    if (assetTypeFilter && !types.includes(assetTypeFilter)) assetTypeFilter = '';
    $('#assets-type-chips').innerHTML = types.length > 1
        ? [''].concat(types).map(t => '<button type="button" class="chip" data-chip="asset" data-value="' + t + '" aria-pressed="' + (t === assetTypeFilter) + '">' + (t ? TYPE_LABEL[t] : 'All') + '</button>').join('')
        : '';
    $('#tx-type-chips').innerHTML = [''].concat(TX_TYPES).map(t =>
        '<button type="button" class="chip" data-chip="tx" data-value="' + t + '" aria-pressed="' + (t === txTypeFilter) + '">' + (t ? t.charAt(0).toUpperCase() + t.slice(1) : 'All') + '</button>').join('');
}

function updateTxFilterDropdown() {
    const select = $('#tx-filter-asset');
    const val = select.value;
    select.innerHTML = '<option value="">All assets</option>' +
        assetsData.map(a => '<option value="' + esc(a.symbol) + '">' + esc(a.symbol) + '</option>').join('');
    select.value = assetsData.some(a => a.symbol === val) ? val : '';
}

function updateAssetDropdowns() {
    const select = $('#transaction-asset');
    const val = select.value;
    select.innerHTML = '<option value="">Select…</option>' +
        assetsData.map(a => '<option value="' + esc(a.symbol) + '">' + esc(a.symbol) + ' – ' + esc(a.name) + '</option>').join('');
    if (assetsData.some(a => a.symbol === val)) select.value = val;
}

// ============== Asset drawer ==============
async function openDrawer(symbol) {
    if (!assetsData.some(a => a.symbol === symbol)) return;
    if (!$('#drawer').classList.contains('open')) focusStack.push(document.activeElement);
    drawerSymbol = symbol;
    $('#drawer').classList.add('open');
    $('#drawer-backdrop').classList.add('open');
    renderDrawer(symbol);
    setTimeout(() => $('#drawer [data-close]').focus(), 30);
}

function closeDrawer() {
    if (!$('#drawer').classList.contains('open')) return;
    $('#drawer').classList.remove('open');
    $('#drawer-backdrop').classList.remove('open');
    drawerSymbol = null;
    const prev = focusStack.pop();
    if (prev && document.contains(prev)) prev.focus();
}

let drawerHistoryToken = 0;
async function renderDrawer(symbol) {
    const asset = assetsData.find(a => a.symbol === symbol);
    if (!asset) { closeDrawer(); return; }
    const pos = portfolioData.find(p => p.symbol === symbol);
    const txs = transactionsData.filter(t => t.asset_symbol === symbol);

    const av = $('#drawer-avatar');
    av.className = 'avatar t-' + asset.asset_type;
    av.textContent = initials(symbol);
    $('#drawer-title').textContent = asset.name;
    $('#drawer-sub').textContent = symbol + ' · ' + (TYPE_LABEL[asset.asset_type] || asset.asset_type) + (asset.platform ? ' · ' + asset.platform : '');

    const attrs = { symbol: symbol };
    const stat = (label, value) => '<div class="stat"><div class="stat-label">' + label + '</div><div class="stat-value num">' + value + '</div></div>';
    let stats = stat('Price', priceCell(asset.current_price)) + stat('Updated', esc(relativeTime(asset.last_updated)));
    if (pos) {
        stats += stat('Quantity', formatNumber(pos.total_amount)) +
                 stat('Value', pos.has_price ? formatCurrency(pos.current_value) : '<span class="muted">n/a</span>') +
                 stat('Invested', formatCurrency(pos.total_invested)) +
                 stat('Return', pos.has_price
                    ? '<span class="' + (pos.profit_loss >= 0 ? 'pos' : 'neg') + '">' + formatSigned(pos.profit_loss) + '</span> <span style="font-size:12px">' + deltaHtml(pos.profit_loss, pos.profit_loss_percent) + '</span>'
                    : '<span class="muted">n/a</span>');
        stats += stat('Dividends <span class="muted">(net)</span>', formatCurrency(pos.dividends)) + stat('Other fees', formatCurrency(pos.other_fees));
    }

    const divs = dividendRows(symbol);
    let divSection;
    if (divs.length) {
        const sum = k => divs.reduce((acc, d) => acc + d[k], 0);
        const item = d =>
            '<li class="tx-item"><span class="tx-tag dividend">dividend</span>' +
            '<div class="tx-item-main"><div class="num">' + formatNumber(d.amount) + ' × ' + esc(perShareText(d)) + '</div>' +
            '<div class="tx-item-date num">Ex-date ' + formatDate(d.transaction_date) + ' · gross ' + formatCurrency(d.total_value) + ', tax ' + formatCurrency(d.fees) + '</div></div>' +
            '<span class="tx-item-total num pos">' + formatSigned(d.net) + '</span></li>';
        const SHOWN = 8;
        divSection =
            '<div class="stats stats-3">' +
                stat('Gross', formatCurrency(sum('total_value'))) + stat('Tax', formatCurrency(sum('fees'))) +
                stat('Net', '<span class="pos">' + formatCurrency(sum('net')) + '</span>') + '</div>' +
            '<ul class="tx-list">' + divs.slice(0, SHOWN).map(item).join('') + '</ul>' +
            (divs.length > SHOWN
                ? '<details class="more"><summary>Show ' + (divs.length - SHOWN) + ' older</summary><ul class="tx-list">' + divs.slice(SHOWN).map(item).join('') + '</ul></details>'
                : '');
    } else {
        divSection = '<div class="chart-empty">' + (asset.asset_type === 'crypto'
            ? 'Crypto pays no dividends.'
            : 'No dividends while you held ' + esc(symbol) + '. Accumulating funds reinvest them instead of paying out.') + '</div>';
    }

    const txList = txs.length
        ? '<ul class="tx-list">' + txs.map(tx => {
            const total = txTotal(tx);
            return '<li class="tx-item"><span class="tx-tag ' + esc(tx.transaction_type) + '">' + esc(tx.transaction_type) + '</span>' +
                '<div class="tx-item-main"><div class="num">' + formatNumber(tx.amount) + ' × ' + formatPrice(tx.price_per_unit) + '</div>' +
                '<div class="tx-item-date num">' + formatDate(tx.transaction_date) + (tx.notes ? ' · ' + esc(tx.notes) : '') + '</div></div>' +
                '<span class="tx-item-total num ' + (total > 0 ? 'pos' : '') + '">' + formatSigned(total) + '</span>' +
                actionBtn('delete-tx', 'trash-2', 'Delete transaction', { id: tx.id }, 'danger') + '</li>';
        }).join('') + '</ul>'
        : '<div class="chart-empty">No transactions for ' + esc(symbol) + ' yet.</div>';

    $('#drawer-body').innerHTML =
        '<div class="drawer-actions">' +
            '<button type="button" class="btn btn-primary btn-sm" data-action="add-tx" data-symbol="' + esc(symbol) + '">' + icon('plus') + 'Transaction</button>' +
            '<button type="button" class="btn btn-secondary btn-sm" data-action="refresh-price" data-symbol="' + esc(symbol) + '">' + icon('refresh-cw') + 'Refresh</button>' +
            '<button type="button" class="btn btn-secondary btn-sm" data-action="update-price" data-symbol="' + esc(symbol) + '">' + icon('pencil') + 'Set price</button>' +
            actionBtn('toggle-watch', 'eye', asset.in_watchlist ? 'Remove from watchlist' : 'Add to watchlist', attrs, 'icon-btn-bordered' + (asset.in_watchlist ? ' is-on' : '')) +
            actionBtn('delete-asset', 'trash-2', 'Delete asset', attrs, 'icon-btn-bordered danger') +
        '</div>' +
        '<div class="stats">' + stats + '</div>' +
        '<section><div class="section-title"><span>Price</span>' +
            '<div class="range-tabs" role="group" aria-label="Chart range">' +
            RANGES.map(r => '<button type="button" class="range-tab" data-range="' + r[0] + '" aria-pressed="' + (r[0] === drawerRange) + '">' + r[1] + '</button>').join('') +
            '</div></div><div class="chart" id="drawer-chart"></div></section>' +
        '<section><div class="section-title"><span>Transactions</span><span class="muted num" style="font-weight:400">' + txs.length + '</span></div>' + txList + '</section>' +
        '<section><div class="section-title"><span>Dividends</span><span class="muted" style="font-weight:400">automatic · ' + formatNumber(settingsData.dividend_tax_rate) + ' % tax</span></div>' + divSection + '</section>';

    renderDrawerChart();
}

async function renderDrawerChart() {
    const symbol = drawerSymbol, range = drawerRange;
    const chart = $('#drawer-chart');
    if (!chart || !symbol) return;
    $$('#drawer .range-tab').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.range === range)));
    const token = ++drawerHistoryToken;
    if (!cachedHistory(symbol, range)) chart.innerHTML = '<div class="chart-empty" style="height:184px;display:grid;place-items:center"><span class="spinner"></span></div>';
    const hist = await loadHistory(symbol, range);
    if (token !== drawerHistoryToken || drawerSymbol !== symbol) return;     // drawer moved on
    if (!hist) { chart.innerHTML = '<div class="chart-empty">Could not load price history.</div>'; return; }
    const asset = assetsData.find(a => a.symbol === symbol) || {};
    renderLineChart(chart, hist.points.map(p => ({ t: new Date(p[0]), v: p[1] })), range, hist.source, asset.asset_type === 'crypto');
}

// ============== Line chart (SVG, crosshair + tooltip) ==============
function renderLineChart(container, points, range, source, isCrypto) {
    range = range || '1y';
    if (points.length < 2) {
        container.innerHTML = '<div class="chart-empty">No market data for this asset' +
            (source === 'local' ? ' – recorded prices will build up a chart each time you refresh.' : '.') + '</div>';
        return;
    }
    const intraday = range === '1d' || range === '1w';
    const axisFmt = t => range === '1d'
        ? t.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })
        : t.toLocaleDateString('de-DE', range === '1y' ? { month: 'short', year: '2-digit' } : { day: '2-digit', month: '2-digit' });
    const tipFmt = t => intraday
        ? t.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
        : t.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' });
    const W = Math.max(container.clientWidth || 0, 280), H = 160;
    const pad = { l: 4, r: 76, t: 10, b: 22 };       // right margin holds the price labels
    const vs = points.map(p => p.v);
    let min = Math.min(...vs), max = Math.max(...vs);
    if (min === max) { min *= 0.98; max *= 1.02; }
    const t0 = points[0].t.getTime(), t1 = points[points.length - 1].t.getTime();
    const x = t => pad.l + (t1 === t0 ? 0.5 : (t - t0) / (t1 - t0)) * (W - pad.l - pad.r);
    const y = v => pad.t + (1 - (v - min) / (max - min)) * (H - pad.t - pad.b);
    const xy = points.map(p => [x(p.t.getTime()), y(p.v)]);
    const line = xy.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    const area = line + ' L' + xy[xy.length - 1][0].toFixed(1) + ' ' + (H - pad.b) + ' L' + xy[0][0].toFixed(1) + ' ' + (H - pad.b) + ' Z';
    const grid = [max, (max + min) / 2, min].map(v =>
        '<line class="grid-line" x1="0" x2="' + (W - pad.r + 6) + '" y1="' + y(v).toFixed(1) + '" y2="' + y(v).toFixed(1) + '"/>' +
        '<text class="axis-label" x="' + W + '" y="' + (y(v) + 4).toFixed(1) + '" text-anchor="end">' + esc(formatPrice(v)) + '</text>').join('');
    const first = points[0], last = points[points.length - 1];
    const change = (last.v - first.v) / first.v * 100;

    container.innerHTML =
        '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Price from ' + esc(formatPrice(first.v)) + ' on ' + esc(formatDate(first.t.toISOString())) +
            ' to ' + esc(formatPrice(last.v)) + ' on ' + esc(formatDate(last.t.toISOString())) + '">' +
            grid + '<path class="area" d="' + area + '"/><path class="line" d="' + line + '"/>' +
            '<text class="axis-label" x="0" y="' + (H - 4) + '">' + esc(axisFmt(first.t)) + '</text>' +
            '<text class="axis-label" x="' + ((W - pad.r) / 2) + '" y="' + (H - 4) + '" text-anchor="middle">' + esc(axisFmt(points[Math.floor(points.length / 2)].t)) + '</text>' +
            '<text class="axis-label" x="' + (W - pad.r) + '" y="' + (H - 4) + '" text-anchor="end">' + esc(axisFmt(last.t)) + '</text>' +
            '<line class="cursor-line" y1="' + pad.t + '" y2="' + (H - pad.b) + '" visibility="hidden"/>' +
            '<circle class="cursor-dot" r="4" visibility="hidden"/>' +
            '<rect x="0" y="0" width="' + W + '" height="' + H + '" fill="transparent"/>' +
        '</svg><div class="tooltip" hidden></div>' +
        '<div class="chart-meta"><span>' + deltaHtml(change, change) + ' ' + (range === '1d' && isCrypto ? 'last 24 hours' : RANGE_TEXT[range]) + '</span>' +
        '<span>' + esc(SOURCE_TEXT[source] || '') + (source && source !== 'local' ? ' · in EUR' : '') + '</span></div>';

    const svg = container.querySelector('svg'), tip = container.querySelector('.tooltip');
    const cl = svg.querySelector('.cursor-line'), dot = svg.querySelector('.cursor-dot');
    svg.addEventListener('mousemove', e => {
        const box = svg.getBoundingClientRect();
        const mx = (e.clientX - box.left) / box.width * W;
        let best = 0;
        xy.forEach((p, i) => { if (Math.abs(p[0] - mx) < Math.abs(xy[best][0] - mx)) best = i; });
        const [px, py] = xy[best];
        cl.setAttribute('x1', px); cl.setAttribute('x2', px); cl.setAttribute('visibility', 'visible');
        dot.setAttribute('cx', px); dot.setAttribute('cy', py); dot.setAttribute('visibility', 'visible');
        tip.innerHTML = '<strong>' + esc(formatPrice(points[best].v)) + '</strong> · ' + esc(tipFmt(points[best].t));
        tip.style.left = (px / W * box.width) + 'px';
        tip.style.top = (py / H * box.height) + 'px';
        tip.hidden = false;
    });
    svg.addEventListener('mouseleave', () => { cl.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); tip.hidden = true; });
}

// ============== Asset search (combobox) ==============
let searchResults = [];
let searchActive = -1;

function initSearchSelect() {
    const input = $('#asset-search');
    const list = $('#asset-search-list');
    let timer;

    const open = () => { list.hidden = false; input.setAttribute('aria-expanded', 'true'); };
    const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); searchActive = -1; };

    input.addEventListener('focus', () => { if (!input.value.trim()) { renderSearchResults(popularAssets.slice(0, 12)); } });
    input.addEventListener('input', () => {
        clearTimeout(timer);
        const query = input.value.trim();
        if (!query) { renderSearchResults(popularAssets.slice(0, 12)); return; }
        timer = setTimeout(async () => {
            list.innerHTML = '<li class="combo-status"><span class="spinner"></span>Searching…</li>';
            open();
            const data = await api('/api/search/assets?q=' + enc(query));
            if (input.value.trim() !== query) return;      // a newer search is on its way
            if (data.success) renderSearchResults(data.data);
            else list.innerHTML = '<li class="combo-status">' + esc(data.error || 'Search failed') + ' – enter the fields manually.</li>';
        }, 350);
    });
    input.addEventListener('keydown', e => {
        const opts = $$('.combo-option', list);
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            if (list.hidden) { open(); return; }
            if (!opts.length) return;
            searchActive = (searchActive + (e.key === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length;
            opts.forEach((o, i) => o.setAttribute('aria-selected', i === searchActive ? 'true' : 'false'));
            opts[searchActive].scrollIntoView({ block: 'nearest' });
            input.setAttribute('aria-activedescendant', opts[searchActive].id);
        } else if (e.key === 'Enter' && !list.hidden && searchActive >= 0) {
            e.preventDefault();
            pickSearchResult(parseInt(opts[searchActive].dataset.index, 10));
        } else if (e.key === 'Escape' && !list.hidden) {
            e.preventDefault(); e.stopPropagation(); close();
        }
    });
    list.addEventListener('mousedown', e => {
        const opt = e.target.closest('.combo-option');
        if (opt) { e.preventDefault(); pickSearchResult(parseInt(opt.dataset.index, 10)); }
    });
    document.addEventListener('mousedown', e => { if (!e.target.closest('.combo')) close(); });
    initSearchSelect.close = close;
    initSearchSelect.open = open;
}

function renderSearchResults(results) {
    const list = $('#asset-search-list');
    searchResults = results;
    searchActive = -1;
    if (!results.length) {
        list.innerHTML = '<li class="combo-status">No results – you can enter symbol and name manually.</li>';
    } else {
        const groups = {};
        results.forEach((r, i) => { const t = r.asset_type || 'other'; (groups[t] = groups[t] || []).push(i); });
        let html = '';
        Object.keys(groups).forEach(t => {
            html += '<li class="combo-group" role="presentation">' + esc(TYPE_LABEL[t] || t) + '</li>';
            groups[t].forEach(i => {
                const a = results[i];
                html += '<li class="combo-option t-' + esc(a.asset_type) + '" role="option" id="combo-opt-' + i + '" data-index="' + i + '" aria-selected="false">' +
                    '<div class="avatar" aria-hidden="true">' + esc(initials(a.symbol)) + '</div>' +
                    '<div class="combo-meta"><div class="asset-name">' + esc(a.name) + '</div>' +
                    '<div class="asset-sym">' + esc(a.symbol) + (a.exchange ? ' · ' + esc(a.exchange) : '') + '</div></div></li>';
            });
        });
        list.innerHTML = html;
    }
    initSearchSelect.open();
}

function pickSearchResult(index) {
    const a = searchResults[index];
    if (!a) return;
    selectAsset(a.symbol, a.name, a.asset_type);
}

function selectAsset(symbol, name, type) {
    $('#asset-symbol').value = symbol;
    $('#asset-name').value = name;
    if (TYPE_LABEL[type]) $('#asset-type').value = type;
    $('#asset-search').value = symbol + ' – ' + name;
    initSearchSelect.close();
    clearFieldError('asset-symbol');
    clearFieldError('asset-name');
}

// ============== Transaction form helpers ==============
const TX_TYPE_INFO = {
    buy: { amount: 'Quantity', price: 'Price per unit (€)', total: 'You pay (incl. fees)', hint: '' },
    sell: { amount: 'Quantity', price: 'Price per unit (€)', total: 'You receive (after fees)', hint: 'You can only sell up to the quantity you hold.' },
    fee: { amount: 'Quantity', price: 'Fee per unit (€)', total: 'Total fee', hint: 'Standalone costs such as custody fees; they reduce your return. For a lump sum enter 1 × total.' }
};

function getTxType() { const r = $('input[name="tx-type"]:checked'); return r ? r.value : 'buy'; }
function setTxType(type) { const r = $('#tx-type-' + type); if (r) r.checked = true; }

function updateTransactionTotal() {
    const amount = parseFloat($('#transaction-amount').value) || 0;
    const price = parseFloat($('#transaction-price').value) || 0;
    const fees = parseFloat($('#transaction-fees').value) || 0;
    const type = getTxType();
    const gross = amount * price;
    $('#transaction-total').textContent = formatCurrency((type === 'buy' || type === 'fee') ? gross + fees : gross - fees);
}

function updateTransactionTypeLabels() {
    const type = getTxType();
    const info = TX_TYPE_INFO[type];
    $('#transaction-amount-label').textContent = info.amount;
    $('#transaction-price-label').textContent = info.price;
    $('#transaction-total-label').textContent = info.total;
    let hint = info.hint;
    const sym = $('#transaction-asset').value;
    if (sym && type === 'sell') {
        const held = portfolioData.find(p => p.symbol === sym);
        hint += (hint ? ' ' : '') + 'Currently held: ' + formatNumber(held ? held.total_amount : 0) + ' ' + sym + '.';
    }
    $('#transaction-type-hint').textContent = hint;
    updateTransactionTotal();
}

function initTransactionForm() {
    ['transaction-amount', 'transaction-price', 'transaction-fees'].forEach(id => $('#' + id).addEventListener('input', updateTransactionTotal));
    $$('input[name="tx-type"]').forEach(r => r.addEventListener('change', updateTransactionTypeLabels));
    $('#transaction-asset').addEventListener('change', e => {
        if (e.target.value) fillCurrentPrice(e.target.value);
        updateTransactionTypeLabels();
    });
}

function setDefaultDate() {
    const input = $('#transaction-date');
    input.value = todayIso();
    input.max = todayIso();
}

function fillCurrentPrice(symbol) {
    const asset = assetsData.find(a => a.symbol === symbol);
    if (asset && asset.current_price > 0 && getTxType() !== 'fee') {
        $('#transaction-price').value = roundPrice(asset.current_price);
        updateTransactionTotal();
    }
}

// ============== Field errors ==============
function showFieldError(fieldId, message) {
    const field = document.getElementById(fieldId);
    if (!field) return;
    const errorEl = field.parentElement.querySelector('.error-text');
    field.classList.add('error');
    field.setAttribute('aria-invalid', 'true');
    if (errorEl) { errorEl.textContent = message; errorEl.classList.add('visible'); field.setAttribute('aria-describedby', errorEl.id); }
    else showToast(message, 'error');
}
function clearFieldError(fieldId) {
    const field = document.getElementById(fieldId);
    if (!field) return;
    field.classList.remove('error');
    field.removeAttribute('aria-invalid');
    const errorEl = field.parentElement.querySelector('.error-text');
    if (errorEl) { errorEl.textContent = ''; errorEl.classList.remove('visible'); }
}
function clearAllErrors(formId) {
    $$('#' + formId + ' .error').forEach(el => { el.classList.remove('error'); el.removeAttribute('aria-invalid'); });
    $$('#' + formId + ' .error-text').forEach(el => { el.textContent = ''; el.classList.remove('visible'); });
}
function focusFirstError(formId) {
    const el = $('#' + formId + ' .error');
    if (el) el.focus();
}

// ============== Open dialogs ==============
function openAddAssetModal(watchlistOnly) {
    $('#add-asset-form').reset();
    clearAllErrors('add-asset-form');
    if (initSearchSelect.close) initSearchSelect.close();
    $('#add-to-watchlist').checked = !!watchlistOnly;
    $('#add-asset-title').textContent = watchlistOnly ? 'Add to watchlist' : 'Add asset';
    openModal('add-asset-modal');
}

function openAddTransactionModal(symbol) {
    if (!assetsData.length) {
        showToast('Add an asset first – transactions belong to an asset.', 'info');
        openAddAssetModal();
        return;
    }
    $('#add-transaction-form').reset();
    clearAllErrors('add-transaction-form');
    setTxType('buy');
    setDefaultDate();
    if (symbol) { $('#transaction-asset').value = symbol; fillCurrentPrice(symbol); }
    updateTransactionTypeLabels();
    openModal('add-transaction-modal');
    if (symbol) setTimeout(() => $('#transaction-amount').focus(), 40);
}
// kept for compatibility with older callers
function openAddTransactionModalForAsset(symbol) { openAddTransactionModal(symbol); }

function openUpdatePriceModal(symbol) {
    const asset = assetsData.find(a => a.symbol === symbol) || {};
    $('#update-price-symbol').value = symbol;
    $('#update-price-asset-name').innerHTML = '<strong>' + esc(asset.name || symbol) + '</strong> <span class="muted mono">' + esc(symbol) + '</span>';
    $('#update-price-value').value = asset.current_price > 0 ? roundPrice(asset.current_price) : '';
    clearAllErrors('update-price-form');
    openModal('update-price-modal');
}

function openSettingsModal() {
    clearAllErrors('settings-form');
    $('#settings-tax-rate').value = settingsData.dividend_tax_rate;
    openModal('settings-modal');
}

async function submitSettings() {
    clearAllErrors('settings-form');
    const raw = $('#settings-tax-rate').value.trim();
    const rate = parseFloat(raw.replace(',', '.'));
    if (raw === '' || isNaN(rate) || rate < 0 || rate > 100) {
        showFieldError('settings-tax-rate', 'Enter a rate between 0 and 100');
        return;
    }
    await withBusy('settings-form', async () => {
        const data = await api('/api/settings', { method: 'PUT', body: { dividend_tax_rate: rate } });
        if (data.success) {
            showToast('Dividend tax rate set to ' + formatNumber(rate) + ' %', 'success');
            closeModal('settings-modal');
            await loadAllData();
            if (drawerSymbol) renderDrawer(drawerSymbol);
        } else showFieldError('settings-tax-rate', data.error || 'Could not save settings');
    });
}

function openCreateDbModal() {
    $('#create-db-form').reset();
    openModal('create-db-modal');
}

// ============== Form submissions ==============
async function submitAddAsset() {
    clearAllErrors('add-asset-form');
    const symbol = $('#asset-symbol').value.trim().toUpperCase();
    const name = $('#asset-name').value.trim();
    const assetType = $('#asset-type').value;
    const platform = $('#asset-platform').value.trim();
    const addToWatchlist = $('#add-to-watchlist').checked;

    let valid = true;
    if (!symbol) { showFieldError('asset-symbol', 'Required – pick a search result or type it'); valid = false; }
    else if (!/^[A-Za-z0-9._\-=^]{1,20}$/.test(symbol)) { showFieldError('asset-symbol', 'Only letters, digits and . _ - = ^'); valid = false; }
    if (!name) { showFieldError('asset-name', 'Required'); valid = false; }
    if (!valid) { focusFirstError('add-asset-form'); return; }

    const existed = assetsData.some(a => a.symbol === symbol);
    await withBusy('add-asset-form', async () => {
        showToast('Adding ' + symbol + ' and fetching its price…', 'info');
        const data = await api('/api/assets', { method: 'POST', body: { symbol, name, asset_type: assetType, platform } });
        if (!data.success) { showToast(data.error || 'Could not add asset', 'error'); return; }

        if (addToWatchlist) {
            const w = await api('/api/watchlist', { method: 'POST', body: { symbol } });
            if (!w.success) showToast('Asset saved, but adding to watchlist failed: ' + (w.error || ''), 'error');
        }
        showToast(symbol + (existed ? ' updated' : ' added') + (addToWatchlist ? ' to your watchlist' : ''), 'success');
        if (!data.price_updated) {
            showToast('No price found for ' + symbol + '. Check the symbol (e.g. VWCE.DE for Xetra) or set the price manually.', 'error');
        }
        closeModal('add-asset-modal');
        await loadAllData();
        if (!addToWatchlist && !existed) openAddTransactionModal(symbol);   // natural next step: record the purchase
    });
}

async function submitAddTransaction() {
    clearAllErrors('add-transaction-form');
    const assetSymbol = $('#transaction-asset').value;
    const transactionType = getTxType();
    const amount = parseFloat($('#transaction-amount').value);
    const pricePerUnit = parseFloat($('#transaction-price').value);
    const feesRaw = $('#transaction-fees').value;
    const fees = feesRaw === '' ? 0 : parseFloat(feesRaw);
    const platform = $('#transaction-platform').value.trim();
    const transactionDate = $('#transaction-date').value;
    const notes = $('#transaction-notes').value.trim();

    let valid = true;
    if (!assetSymbol) { showFieldError('transaction-asset', 'Select an asset'); valid = false; }
    if (!(amount > 0)) { showFieldError('transaction-amount', 'Enter a positive number'); valid = false; }
    if (!(pricePerUnit > 0)) { showFieldError('transaction-price', 'Enter a positive number'); valid = false; }
    if (isNaN(fees) || fees < 0) { showFieldError('transaction-fees', 'Can’t be negative'); valid = false; }
    if (!transactionDate) { showFieldError('transaction-date', 'Pick a date'); valid = false; }
    else if (transactionDate > todayIso()) { showFieldError('transaction-date', 'Can’t be in the future'); valid = false; }
    if (transactionType === 'sell' && assetSymbol && amount > 0) {
        const held = (portfolioData.find(p => p.symbol === assetSymbol) || {}).total_amount || 0;
        if (amount > held + 1e-9) { showFieldError('transaction-amount', 'You only hold ' + formatNumber(held)); valid = false; }
    }
    if (!valid) { focusFirstError('add-transaction-form'); return; }

    await withBusy('add-transaction-form', async () => {
        const data = await api('/api/transactions', { method: 'POST', body: {
            asset_symbol: assetSymbol, transaction_type: transactionType, amount,
            price_per_unit: pricePerUnit, fees, platform, transaction_date: transactionDate, notes } });
        if (data.success) {
            showToast(transactionType.charAt(0).toUpperCase() + transactionType.slice(1) + ' of ' + assetSymbol + ' saved', 'success');
            closeModal('add-transaction-modal');
            await loadAllData();
        } else showToast(data.error || 'Could not add transaction', 'error');
    });
}

async function submitUpdatePrice() {
    clearAllErrors('update-price-form');
    const symbol = $('#update-price-symbol').value;
    const price = parseFloat($('#update-price-value').value);
    if (!(price > 0)) { showFieldError('update-price-value', 'Enter a positive price'); return; }
    await withBusy('update-price-form', async () => {
        const data = await api('/api/assets/' + enc(symbol) + '/price', { method: 'PUT', body: { price } });
        if (data.success) { showToast('Price for ' + symbol + ' saved', 'success'); closeModal('update-price-modal'); await loadAllData(); }
        else showToast(data.error || 'Could not update price', 'error');
    });
}

async function submitCreateDb() {
    const name = $('#new-db-name').value.trim();
    if (!name) { showToast('Enter a name for the database', 'error'); return; }
    await withBusy('create-db-form', async () => {
        const data = await api('/api/databases/create', { method: 'POST', body: { name } });
        if (data.success) {
            showToast('Created database “' + name + '”', 'success');
            closeModal('create-db-modal');
            closeDrawer();
            await loadDatabases();
            await loadAllData();
        } else showToast(data.error || 'Could not create database', 'error');
    });
}

// ============== Actions ==============
async function switchDatabase(dbPath) {
    if (!dbPath) return;
    const data = await api('/api/databases/load', { method: 'POST', body: { database: dbPath } });
    if (data.success) {
        closeDrawer();
        showToast('Switched to ' + dbPath.replace(/^data\//, '').replace(/\.db$/, ''), 'success');
        renderSkeletons();
        historyCache.clear();
        await loadAllData();
    } else showToast(data.error || 'Could not switch database', 'error');
    await loadDatabases();
}

let refreshInProgress = false;
async function refreshPrices() {
    if (refreshInProgress) { showToast('A price refresh is already running', 'info'); return; }
    if (!assetsData.length) { showToast('No assets to refresh yet', 'info'); return; }
    refreshInProgress = true;
    const btn = $('#btn-refresh');
    btn.disabled = true;
    btn.classList.add('is-busy');
    showToast('Refreshing ' + plural(assetsData.length, 'price') + '… this can take a moment.', 'info');
    try {
        const data = await api('/api/prices/refresh', { method: 'POST' });
        if (data.success) {
            const failed = Object.keys(data.details || {}).filter(k => !data.details[k]);
            if (failed.length) showToast('Updated ' + data.updated + ' of ' + data.total + '. No price for ' + failed.join(', ') + ' – set it manually in the asset details.', 'error');
            else showToast('All ' + plural(data.total, 'price') + ' updated', 'success');
            historyCache.clear();
            await loadAllData();
        } else showToast(data.error || 'Could not refresh prices', 'error');
    } finally {
        btn.disabled = false;
        btn.classList.remove('is-busy');
        refreshInProgress = false;
    }
}

async function refreshSinglePrice(symbol, btn) {
    if (btn) { btn.disabled = true; btn.classList.add('is-busy'); }
    const data = await api('/api/prices/refresh/' + enc(symbol), { method: 'POST' });
    if (btn) { btn.disabled = false; btn.classList.remove('is-busy'); }
    if (data.success) { showToast(symbol + ': ' + formatPrice(data.price), 'success'); await loadAllData(); }
    else showToast((data.error || 'Price update failed') + ' – you can set it manually.', 'error');
}

async function deleteAsset(symbol) {
    const txCount = transactionsData.filter(t => t.asset_symbol === symbol).length;
    const ok = await confirmDialog('Delete ' + symbol + '?',
        (txCount ? 'This also deletes its ' + plural(txCount, 'transaction') + ' and price history. ' : '') + 'This can’t be undone.', 'Delete asset');
    if (!ok) return;
    const data = await api('/api/assets/' + enc(symbol), { method: 'DELETE' });
    if (data.success) { closeDrawer(); showToast(symbol + ' deleted', 'success'); await loadAllData(); }
    else showToast(data.error || 'Could not delete asset', 'error');
}

async function deleteTransaction(id) {
    const tx = transactionsData.find(t => t.id === id);
    const what = tx ? tx.transaction_type + ' of ' + formatNumber(tx.amount) + ' ' + tx.asset_symbol + ' on ' + formatDate(tx.transaction_date) : 'this transaction';
    const ok = await confirmDialog('Delete transaction?', 'Delete the ' + what + '? Holdings and returns are recalculated.', 'Delete');
    if (!ok) return;
    const data = await api('/api/transactions/' + id, { method: 'DELETE' });
    if (data.success) { showToast('Transaction deleted', 'success'); await loadAllData(); }
    else showToast(data.error || 'Could not delete transaction', 'error');
}

async function toggleWatchlist(symbol) {
    const asset = assetsData.find(a => a.symbol === symbol);
    if (!asset) return;
    const data = asset.in_watchlist
        ? await api('/api/watchlist/' + enc(symbol), { method: 'DELETE' })
        : await api('/api/watchlist', { method: 'POST', body: { symbol } });
    if (!data.success) { showToast(data.error || 'Could not update watchlist', 'error'); return; }
    showToast(symbol + (asset.in_watchlist ? ' removed from' : ' added to') + ' watchlist', 'success');
    await loadAllData();
}

async function removeFromWatchlist(symbol) {
    const data = await api('/api/watchlist/' + enc(symbol), { method: 'DELETE' });
    if (!data.success) { showToast(data.error || 'Could not remove from watchlist', 'error'); return; }
    showToast(symbol + ' removed from watchlist', 'success');
    await loadAllData();
}

// One delegated handler for every [data-action] element (table rows, buttons, links)
function initActions() {
    document.addEventListener('click', e => {
        const chip = e.target.closest('[data-chip]');
        if (chip) {
            if (chip.dataset.chip === 'asset') { assetTypeFilter = chip.dataset.value; renderAssetsTable(); }
            else { txTypeFilter = chip.dataset.value; txCurrentPage = 1; renderTransactionsTable(); }
            renderChips();
            return;
        }
        const rangeBtn = e.target.closest('.range-tab');
        if (rangeBtn) { drawerRange = rangeBtn.dataset.range; renderDrawerChart(); return; }
        const pageBtn = e.target.closest('[data-page-num]');
        if (pageBtn && !pageBtn.disabled) { txCurrentPage = parseInt(pageBtn.dataset.pageNum, 10); renderTransactionsTable(); return; }

        const el = e.target.closest('[data-action]');
        if (!el) return;
        const action = el.dataset.action;
        // A button inside a clickable row must not also open the row
        if (el.tagName === 'TR' && e.target.closest('button, a')) return;
        if (el.tagName === 'A') e.preventDefault();
        const sym = el.dataset.symbol;
        switch (action) {
            case 'open-drawer': openDrawer(sym); break;
            case 'add-tx': openAddTransactionModal(sym); break;
            case 'update-price': openUpdatePriceModal(sym); break;
            case 'refresh-price': refreshSinglePrice(sym, el); break;
            case 'toggle-watch': toggleWatchlist(sym); break;
            case 'delete-asset': deleteAsset(sym); break;
            case 'unwatch': removeFromWatchlist(sym); break;
            case 'delete-tx': deleteTransaction(parseInt(el.dataset.id, 10)); break;
            case 'open-add-asset': openAddAssetModal(); break;
            case 'open-add-watch': openAddAssetModal(true); break;
            case 'open-add-tx': openAddTransactionModal(); break;
        }
    });
    // Keyboard: Enter/Space on a focused clickable row opens its details
    document.addEventListener('keydown', e => {
        if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('tr.clickable')) {
            e.preventDefault();
            openDrawer(e.target.dataset.symbol);
        }
    });
}

// ============== Init ==============
function bindForm(id, handler) {
    $('#' + id).addEventListener('submit', e => { e.preventDefault(); handler(); });
}

document.addEventListener('DOMContentLoaded', () => {
    applyThemeButton();
    initModals();
    initActions();
    initTableSorting();
    initSearchSelect();
    initTransactionForm();
    initChartTooltips();

    bindForm('add-asset-form', submitAddAsset);
    bindForm('add-transaction-form', submitAddTransaction);
    bindForm('update-price-form', submitUpdatePrice);
    bindForm('create-db-form', submitCreateDb);
    bindForm('settings-form', submitSettings);
    $('#btn-settings').addEventListener('click', openSettingsModal);

    $('#btn-theme').addEventListener('click', toggleTheme);
    $('#btn-refresh').addEventListener('click', refreshPrices);
    $('#btn-new-db').addEventListener('click', openCreateDbModal);
    $('#btn-menu').addEventListener('click', openSidebar);
    $('#sidebar-backdrop').addEventListener('click', closeSidebar);
    $('#drawer-backdrop').addEventListener('click', closeDrawer);
    $('#drawer [data-close]').addEventListener('click', closeDrawer);
    $('#database-select').addEventListener('change', e => switchDatabase(e.target.value));
    $('#confirm-ok').addEventListener('click', () => resolveConfirm(true));
    $('#confirm-cancel').addEventListener('click', () => resolveConfirm(false));
    $('#assets-filter').addEventListener('input', renderAssetsTable);
    $('#tx-filter-asset').addEventListener('change', () => { txCurrentPage = 1; renderTransactionsTable(); });

    window.addEventListener('hashchange', () => showPage(currentPage()));
    showPage(currentPage());
    setDefaultDate();
    renderSkeletons();
    loadDatabases();
    loadAllData();
});
