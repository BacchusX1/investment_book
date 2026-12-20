# Investment Portfolio Tracker – User Handbook

1. [Getting started](#getting-started)
2. [The interface](#the-interface)
3. [Assets](#assets)
4. [Transactions](#transactions)
5. [Watchlist](#watchlist)
6. [Databases](#databases)
7. [Server management](#server-management)
8. [Troubleshooting](#troubleshooting)

---

## Getting started

```bash
git clone https://github.com/BacchusX1/investment_book.git
cd investment_book
pip install -r requirements.txt
python demo.py        # option 1 launches the web interface
```

Your browser opens `http://127.0.0.1:5000`. On first run an empty database (`my_assets.db`)
is created. The empty screens show a button for the next step: add an asset, then record what
you bought.

Want sample data first? `python demo.py` → option 3 creates `data/demo_portfolio.db`;
pick **demo_portfolio** in the database selector at the bottom of the sidebar.

---

## The interface

| Area | What it does |
|------|--------------|
| **Sidebar** | Pages (Overview, Assets, Transactions, Watchlist) with item counts, the database selector and the light/dark switch. On small screens it opens from the menu button. |
| **Top bar** | Page title, when prices were last updated, and the main actions: **Refresh prices**, **+ Asset**, **+ Transaction** (or **Add to watchlist** on the Watchlist page). |
| **Asset details** | Click any asset row (or a bar in *Return by position*) to open a side panel with its numbers, price history, transactions and all actions for that asset. |

Pages have their own address (`#/assets`, `#/transactions` …), so the browser's back button
and bookmarks work. The theme follows your system setting until you switch it; the choice is remembered.

### Overview

- **Portfolio value** – current value of everything you hold
- **Invested** – what you put in: buys incl. fees minus sale proceeds
- **Total return** – value + dividends (after tax) − standalone fees − invested, in € and %
- **Income** – all dividends after tax minus standalone fees, including positions you have sold
- **Allocation** – value by asset type, with amounts and percentages
- **Return by position** – return in % for your largest positions (hover for the € amount)
- **Holdings** – all current positions with a 1-year trend line; sortable by any column

If a position has no price, a yellow notice lists it: its value and return show *n/a* until
you refresh prices or set the price manually.

---

## Assets

### Adding an asset

1. Click **+ Asset**
2. Type a name or ticker in **Search**, e.g. *Apple*, *VWCE*, *BTC*. Use the arrow keys and Enter, or click a result:
   - Stocks, ETFs, funds and futures come from Yahoo Finance (with the exchange shown)
   - Crypto comes from CoinGecko
3. Symbol, name and type are filled in. Add a platform if you like (e.g. *Trade Republic*)
4. Click **Add asset**. The price is fetched right away and the **Add transaction** form opens
   so you can record the purchase. Tick **Add to watchlist** instead if you only want to follow it.

| Type | Example symbols | Price source |
|------|-----------------|--------------|
| Stock | AAPL, MSFT, VOD.L | Yahoo Finance |
| ETF | VWCE.DE, IWDA.AS, SPY | Yahoo Finance |
| Crypto | BTC, ETH, SOL | CoinGecko |
| Bond | various | Yahoo Finance |
| Commodity | GC=F (gold) | Yahoo Finance |

Use the exchange suffix for European listings (e.g. `VWCE.DE` for Xetra). All prices are
converted to EUR; London prices quoted in pence are handled correctly.

Re-adding an asset that already exists only updates its name, type and platform – its
transactions are kept.

### Prices

- **All assets**: **Refresh prices** in the top bar
- **One asset**: open its details → **Refresh**
- **Manually**: open its details → **Set price** (useful for unlisted assets). Kept until the next successful refresh.

### Price charts

The details panel shows a price chart with **1D**, **1W**, **1M** and **1Y** tabs (1Y by default),
loaded from Yahoo Finance (stocks, ETFs, major coins) or CoinGecko (other coins) and converted to
EUR at today's exchange rate. Hover the chart to read the price at any point.
1D is the last trading day for stocks and the last 24 hours for crypto.

The 1-year history of every position you hold is loaded in the background when the app opens
and shown as a small trend line in the **1Y** column of the Holdings table (wide screens).
Charts are cached for a while (5 minutes for 1D up to 6 hours for 1Y); **Refresh prices** reloads them.

Assets without market data (e.g. manually priced ones) chart the prices recorded by refreshes
and manual updates instead (kept for 365 days).

### Deleting an asset

Open its details → trash icon → confirm. This also deletes its transactions and price history.

---

## Transactions

### Adding a transaction

Click **+ Transaction** (or **+** on an asset row, or **Transaction** in the asset details), then:

1. Pick the type: **Buy**, **Sell** or **Fee** (dividends are added automatically, see below)
2. Choose the asset and the date (today by default, no future dates)
3. Enter quantity and price per unit in EUR. The current price is filled in for buys and sells.
4. Optionally add fees, platform and notes
5. The box at the bottom shows what you pay or receive. Click **Add transaction**.

| Type | Quantity × price means | Effect |
|------|------------------------|--------|
| **Buy** | units bought × price | increases quantity |
| **Sell** | units sold × price | decreases quantity – you can't sell more than you hold |
| **Fee** | e.g. 1 × custody fee | no quantity change; reduces return |

**How return is calculated** (per asset):

```
Invested = buys (incl. fees) − sell proceeds (after fees)
Return   = current value + dividends (after tax) − standalone fees − invested
```

### Dividends (automatic)

You don't enter dividends. The app loads every payout per share from Yahoo Finance and calculates
what you received: **shares held before the ex-dividend date × payout per share**, converted to EUR
at the exchange rate of the ex-date (London prices in pence are handled).

- Dividends count **after tax**. The rate is set per database under **Settings** (sidebar) and
  defaults to **27.5 %** – the Austrian KESt. Foreign withholding tax (e.g. 15 % US with W-8BEN)
  is credited up to 15 %, so the total stays 27.5 %. If a country withholds more (e.g. 35 %
  Switzerland) and you don't reclaim the excess there, set a higher effective rate.
- They appear in **Transactions** marked *auto* (Tax column = tax withheld, Total = net) and in
  each asset's details panel with gross, tax and net. They can't be deleted – change the buys and
  sells instead; payouts are recalculated immediately, also for backdated trades.
- New payouts are picked up with **Refresh prices** (at most once a day per asset) and when you add an asset.
- Crypto and **accumulating funds** (e.g. VWCE.DE) pay nothing. The yearly *ausschüttungsgleiche
  Erträge* of accumulating funds, which are taxed in Austria via OeKB data, are not covered.
- Dividend transactions entered by hand in older versions are removed when a database is first
  opened, so nothing is counted twice.

### History

The **Transactions** page lists everything, including automatic dividends, newest first, 25 per page. Filter by asset and
type; hover the note icon to read a note. The **Total** column shows the cash effect
(money out is negative, money in positive). Each asset's details panel also lists its transactions.

### Deleting a transaction

Click the trash icon and confirm. You can't delete a buy that later sells depend on – delete
those sells first.

---

## Watchlist

Follow prices of assets you don't own (yet).

- **Add**: **Add to watchlist** on the Watchlist page, or the eye icon on the Assets page / in the asset details
- **Remove**: the crossed-out eye on the Watchlist page, or the highlighted eye icon elsewhere
- **Buy**: the **+** on a watchlist row opens the transaction form for that asset

---

## Databases

Each database is a separate portfolio (an SQLite `.db` file).

- **Switch**: the selector at the bottom of the sidebar
- **Create**: the **+** next to it; the app switches to the new, empty database

Files live in the project root or in `data/`:
- `my_assets.db` – default
- `data/demo_portfolio.db` – demo data (`python demo.py` → option 3)

---

## Server management

```bash
python demo.py          # option 1, or: python src/web_frontend.py
```

The server runs at `http://127.0.0.1:5000`. Stop it with `Ctrl+C`; if it runs in the background:

```bash
kill $(lsof -t -i:5000)
```

---

## Troubleshooting

**Interface won't load** – check the server is running (`lsof -i :5000`), restart it, then reload the page.

**No price for an asset** – check the symbol (exchange suffix, e.g. `.DE`), wait a minute if
CoinGecko rate-limited you, or set the price manually in the asset details.

**Old interface after an update** – restart the server and hard-refresh the browser (`Ctrl+Shift+R`).

**Database errors** – make sure the project folder is writable and don't edit the `.db` file
while the server is running.

### Keyboard

| Key | Action |
|-----|--------|
| `Tab` / `Shift+Tab` | Move between controls; table rows are focusable |
| `Enter` / `Space` on a row | Open asset details |
| `↑` `↓` `Enter` in Search | Choose a search result |
| `Escape` | Close the dialog, details panel or search results |
