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
- **Total return** – value + dividends − standalone fees − invested, in € and %
- **Income** – dividends minus standalone fees
- **Allocation** – value by asset type, with amounts and percentages
- **Return by position** – return in % for your largest positions (hover for the € amount)
- **Holdings** – all current positions; sortable by any column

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

Every refresh is recorded, so the **Price history** chart in the details panel grows over time
(kept for 365 days).

### Deleting an asset

Open its details → trash icon → confirm. This also deletes its transactions and price history.

---

## Transactions

### Adding a transaction

Click **+ Transaction** (or **+** on an asset row, or **Transaction** in the asset details), then:

1. Pick the type: **Buy**, **Sell**, **Dividend** or **Fee**
2. Choose the asset and the date (today by default, no future dates)
3. Enter quantity and price per unit in EUR. The current price is filled in for buys and sells.
4. Optionally add fees, platform and notes
5. The box at the bottom shows what you pay or receive. Click **Add transaction**.

| Type | Quantity × price means | Effect |
|------|------------------------|--------|
| **Buy** | units bought × price | increases quantity |
| **Sell** | units sold × price | decreases quantity – you can't sell more than you hold |
| **Dividend** | shares held × dividend per share (for a lump sum enter 1 × total) | no quantity change; adds to return |
| **Fee** | e.g. 1 × custody fee | no quantity change; reduces return |

**How return is calculated** (per asset):

```
Invested = buys (incl. fees) − sell proceeds (after fees)
Return   = current value + dividends (after fees) − standalone fees − invested
```

### History

The **Transactions** page lists everything, newest first, 25 per page. Filter by asset and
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
