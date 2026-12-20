# Investment Portfolio Tracker

Personal investment tracking application with **modern web interface** and multi-currency support. Tracks stocks, ETFs, and cryptocurrencies with real-time pricing.

![Dashboard](screenshots/dashboard.png)

## Features

- **Overview** – portfolio value, invested capital, total return and income at a glance; allocation by asset type and return per position
- **Price charts** – 1D / 1W / 1M / 1Y market history for every asset (Yahoo Finance, CoinGecko), plus a 1-year trend line per holding
- **Asset details** – side panel per asset with its chart, transactions and all actions
- **Search** – find stocks, ETFs and funds by name or ticker (Yahoo Finance) and 15,000+ coins (CoinGecko)
- **Transactions** – buys, sells and fees, with filters and pagination
- **Automatic dividends** – calculated from Yahoo Finance payouts and your holdings on each ex-date, in EUR, after a configurable tax rate (default 27.5 % Austrian KESt)
- **Watchlist** – follow prices without holding
- **EUR everywhere** – automatic conversion from any quote currency (incl. London pence)
- **Multiple portfolios** – switch or create SQLite databases from the sidebar
- **Light & dark theme**, keyboard friendly, responsive down to phone size; no front-end build step or CDN scripts

## Quick Start

```bash
git clone https://github.com/BacchusX1/investment_book.git
cd investment_book
pip install -r requirements.txt

# Launch web interface (opens in browser)
python src/web_frontend.py
```

Or use the demo launcher:
```bash
python demo.py  # Choose option 1 for web interface
```

## Supported Assets

| Type | Source | Examples |
|------|--------|----------|
| **Stocks** | Yahoo Finance | AAPL, MSFT, GOOGL |
| **ETFs** | Yahoo Finance | VWCE.DE, SPY, QQQ |
| **Crypto** | CoinGecko | BTC, ETH, SOL (15,000+ coins) |
| **Bonds** | Yahoo Finance | Various bond tickers |
| **Commodities** | Yahoo Finance | GC=F (Gold), etc. |

All prices automatically converted to EUR.

## Project Structure

```
investment_book/
├── demo.py                    # Main launcher
├── src/
│   ├── backend.py            # Core logic & database
│   └── web_frontend.py       # Flask web server
├── templates/
│   ├── index.html            # Page markup (app shell, dialogs)
│   └── _icons.svg            # Lucide icon sprite (inline)
├── static/
│   ├── css/app.css           # Design tokens + components (light/dark)
│   └── js/app.js             # Front-end logic (plain JS, no build)
├── docs/
│   └── handbook.md           # User documentation
├── tests/                    # Test suite
└── my_assets.db              # SQLite database (default)
```

## API Endpoints

The web interface provides a REST API:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/portfolio` | GET | Get portfolio summary |
| `/api/assets` | GET/POST | List/add assets |
| `/api/watchlist` | GET/POST | List/add to watchlist |
| `/api/transactions` | GET/POST | List/add transactions |
| `/api/assets/<symbol>` | DELETE | Delete asset (and its transactions) |
| `/api/assets/<symbol>/price` | PUT | Set price manually |
| `/api/watchlist/<symbol>` | DELETE | Remove from watchlist |
| `/api/transactions/<id>` | DELETE | Delete transaction |
| `/api/prices/refresh` | POST | Refresh all prices |
| `/api/prices/refresh/<symbol>` | POST | Refresh one asset's price |
| `/api/dividends` | GET | Calculated dividend payouts (`?symbol=` optional) and income totals |
| `/api/settings` | GET / PUT | Per-database settings (`dividend_tax_rate`, 0–100) |
| `/api/assets/<symbol>/history` | GET | Market price history in EUR for charts (`?range=1d\|1w\|1m\|1y`) |
| `/api/price-history` | GET | Recorded price history (`?symbol=` optional) |
| `/api/search/assets` | GET | Search assets by name or ticker |
| `/api/popular-assets` | GET | Popular assets for quick selection |
| `/api/databases` | GET | List available databases |
| `/api/databases/load` | POST | Switch to a different database |
| `/api/databases/create` | POST | Create a new database |

Failed requests return `{"success": false, "error": "<reason>"}` with HTTP 400 (invalid input),
404 (not found) or 500.

## Documentation

See [docs/handbook.md](docs/handbook.md) for detailed usage instructions.

## Testing

```bash
python -m pytest tests        # or: python demo.py -> option 2
```

All external APIs are mocked in the tests, so they run offline.

## Demo Data

`python demo.py` -> option 3 creates `data/demo_portfolio.db` with sample assets and
transactions. Select it in the database dropdown at the bottom of the sidebar.

## Troubleshooting

**Web interface won't start**: Install the dependencies (`pip install -r requirements.txt`)
**Price updates failing**: Check internet; API rate limits may apply (especially for crypto)
**Database errors**: Ensure write permissions in the project directory

## License

Open source - use and modify as needed for personal investment tracking.
