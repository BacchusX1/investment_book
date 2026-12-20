import datetime
import sqlite3
import yfinance as yf
import requests
import pandas as pd
import time
import logging
import re
import threading
from typing import Optional, List, Dict, Tuple

# This script holds all backend functions for the investment book

# Configure logging to avoid I/O errors when stdout is unavailable
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Safe print function that won't crash on I/O errors
def safe_print(msg):
    try:
        print(msg)
    except (IOError, OSError):
        logger.info(msg)


# ============== Constants ==============

VALID_ASSET_TYPES = ('stock', 'etf', 'crypto', 'bond', 'commodity')
# Dividends are not a transaction type: they are calculated from Yahoo payouts (see dividend_events)
VALID_TRANSACTION_TYPES = ('buy', 'sell', 'fee')
MAX_SYMBOL_LENGTH = 20
MAX_NAME_LENGTH = 100
MAX_PLATFORM_LENGTH = 100
MAX_NOTES_LENGTH = 500
# Letters, digits and . _ - = ^ (covers e.g. VWCE.DE, BTC-USD, GC=F, ^GSPC)
SYMBOL_PATTERN = re.compile(r'^[A-Za-z0-9._\-=^]{1,20}$')
PRICE_HISTORY_RETENTION_DAYS = 365
CRYPTO_CACHE_TTL_SECONDS = 3600
FX_CACHE_TTL_SECONDS = 900
HOLDINGS_EPSILON = 1e-9
DIVIDEND_SYNC_MAX_AGE_SECONDS = 24 * 3600
SCHEMA_VERSION = 1

# Per-database settings and their defaults.
# Austria: 27.5 % KESt on dividends; foreign withholding tax is credited up to 15 %,
# so the total burden is 27.5 % in the normal case.
DEFAULT_SETTINGS = {'dividend_tax_rate': 27.5}

# Fallback exchange rates (approximate, used only when API fails)
FALLBACK_RATES = {
    'USD': 0.92,
    'GBP': 1.17,
    'CHF': 1.05,
    'JPY': 0.0061,
}

# Quote currencies reported in minor units (pence, cents): major currency and divisor
MINOR_UNIT_CURRENCIES = {
    'GBp': ('GBP', 100.0),
    'GBX': ('GBP', 100.0),
    'ZAc': ('ZAR', 100.0),
    'ILA': ('ILS', 100.0),
}

# Process-wide caches. A new InvestmentTracker is created for every web request,
# so per-instance caches would be thrown away immediately.
_crypto_cache: Dict[str, object] = {'map': None, 'timestamp': None}
_fx_cache: Dict[str, Tuple[float, float]] = {}
# Daily EUR{CUR}=X closes for dividend conversion: currency -> (fetched_at, Series)
_fx_history_cache: Dict[str, Tuple[float, 'pd.Series']] = {}

# Market price history (charts). Key: (symbol, range) -> (expires_at, payload)
_history_cache: Dict[Tuple[str, str], Tuple[float, Dict]] = {}
_history_lock = threading.Lock()

# CoinGecko's free tier allows only a few calls per minute: serialise and space them out
_coingecko_lock = threading.Lock()
_coingecko_last_call = [0.0]
COINGECKO_MIN_INTERVAL = 1.2

# Chart ranges: Yahoo period/interval, CoinGecko days, local cutoff and cache lifetime
HISTORY_RANGES = {
    '1d': {'yf_period': '1d', 'yf_interval': '5m', 'cg_days': 1, 'days': 1, 'ttl': 300},
    '1w': {'yf_period': '5d', 'yf_interval': '30m', 'cg_days': 7, 'days': 7, 'ttl': 900},
    '1m': {'yf_period': '1mo', 'yf_interval': '1h', 'cg_days': 30, 'days': 31, 'ttl': 3600},
    '1y': {'yf_period': '1y', 'yf_interval': '1d', 'cg_days': 365, 'days': 366, 'ttl': 6 * 3600},
}
MAX_HISTORY_POINTS = 400

PRIORITY_CRYPTO_MAPPING = {
    'BTC': 'bitcoin',
    'ETH': 'ethereum',
    'BNB': 'binancecoin',
    'ADA': 'cardano',
    'SOL': 'solana',
    'DOT': 'polkadot',
    'MATIC': 'matic-network',
    'AVAX': 'avalanche-2',
    'LINK': 'chainlink',
    'UNI': 'uniswap',
    'LTC': 'litecoin',
    'XRP': 'ripple',
    'DOGE': 'dogecoin',
    'ATOM': 'cosmos',
    'VET': 'vechain',
    'ALGO': 'algorand',
    'ICP': 'internet-computer',
    'FIL': 'filecoin',
    'TRX': 'tron',
    'ETC': 'ethereum-classic',
    'XLM': 'stellar',
    'SHIB': 'shiba-inu',
}


class InvestmentTracker:
    def __init__(self, db_path: str = "my_assets.db"):
        self.db_path = db_path
        # Human-readable reason for the last failed operation (shown in the UI)
        self.last_error: Optional[str] = None
        self.initialize_database()

    def _fail(self, message: str) -> bool:
        """Record an error message for the caller and return False."""
        self.last_error = message
        safe_print(f"Error: {message}")
        return False

    # ============== Database Setup ==============

    def _get_connection(self) -> sqlite3.Connection:
        """Get a database connection with foreign keys enabled."""
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize_database(self):
        """Initialize a SQL-based database to track investments."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Create assets table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                asset_type TEXT NOT NULL,
                platform TEXT,
                current_price REAL DEFAULT 0.0,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Create transactions table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_symbol TEXT NOT NULL,
                transaction_type TEXT NOT NULL,
                amount REAL NOT NULL,
                price_per_unit REAL NOT NULL,
                total_value REAL NOT NULL,
                fees REAL DEFAULT 0.0,
                platform TEXT,
                transaction_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                notes TEXT,
                FOREIGN KEY (asset_symbol) REFERENCES assets (symbol) ON DELETE CASCADE
            )
        ''')

        # Create price_history table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_symbol TEXT NOT NULL,
                price REAL NOT NULL,
                date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (asset_symbol) REFERENCES assets (symbol) ON DELETE CASCADE
            )
        ''')

        # Create watchlist table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_symbol TEXT UNIQUE NOT NULL,
                added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                notes TEXT,
                FOREIGN KEY (asset_symbol) REFERENCES assets (symbol) ON DELETE CASCADE
            )
        ''')

        # Create indexes for commonly queried columns
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_asset ON transactions(asset_symbol)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_price_history_asset ON price_history(asset_symbol)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_price_history_date ON price_history(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_watchlist_asset ON watchlist(asset_symbol)')

        # Dividend payouts per share from Yahoo, with the EUR multiplier on the ex-date
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS dividend_events (
                asset_symbol TEXT NOT NULL,
                ex_date TEXT NOT NULL,
                amount_per_share REAL NOT NULL,
                currency TEXT,
                fx_to_eur REAL NOT NULL,
                PRIMARY KEY (asset_symbol, ex_date),
                FOREIGN KEY (asset_symbol) REFERENCES assets (symbol) ON DELETE CASCADE
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        ''')
        columns = {row[1] for row in cursor.execute("PRAGMA table_info(assets)")}
        if 'dividends_synced_at' not in columns:
            cursor.execute("ALTER TABLE assets ADD COLUMN dividends_synced_at TIMESTAMP")

        self._migrate(cursor)
        conn.commit()
        conn.close()

    def _migrate(self, cursor):
        """One-time data migrations, tracked with PRAGMA user_version."""
        version = cursor.execute("PRAGMA user_version").fetchone()[0]
        if version < 1:
            # Dividends are now calculated automatically: drop manually entered ones
            cursor.execute("DELETE FROM transactions WHERE transaction_type = 'dividend'")
            if cursor.rowcount:
                safe_print(f"Removed {cursor.rowcount} manual dividend transaction(s): dividends are now automatic")
        if version < SCHEMA_VERSION:
            cursor.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ============== Settings ==============

    def get_settings(self) -> Dict:
        """All settings of this database, defaults filled in."""
        conn = self._get_connection()
        rows = dict(conn.execute("SELECT key, value FROM settings").fetchall())
        conn.close()
        settings = dict(DEFAULT_SETTINGS)
        if 'dividend_tax_rate' in rows:
            try:
                settings['dividend_tax_rate'] = float(rows['dividend_tax_rate'])
            except ValueError:
                pass
        return settings

    def update_settings(self, values: Dict) -> bool:
        """Update settings; currently only dividend_tax_rate (0-100 %)."""
        self.last_error = None
        if not isinstance(values, dict) or not values:
            return self._fail("No settings given")
        unknown = set(values) - set(DEFAULT_SETTINGS)
        if unknown:
            return self._fail(f"Unknown setting: {', '.join(sorted(unknown))}")
        try:
            rate = float(values['dividend_tax_rate'])
        except (TypeError, ValueError):
            return self._fail("Dividend tax rate must be a number")
        if not 0 <= rate <= 100 or rate != rate:
            return self._fail("Dividend tax rate must be between 0 and 100")
        conn = self._get_connection()
        conn.execute("INSERT INTO settings (key, value) VALUES ('dividend_tax_rate', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(rate),))
        conn.commit()
        conn.close()
        return True

    # ============== Input Validation ==============

    def _validate_symbol(self, symbol: str) -> str:
        """Validate and normalize an asset symbol. Returns uppercased symbol."""
        if not symbol or not isinstance(symbol, str):
            raise ValueError("Symbol is required")
        symbol = symbol.strip().upper()
        if len(symbol) > MAX_SYMBOL_LENGTH:
            raise ValueError(f"Symbol must be at most {MAX_SYMBOL_LENGTH} characters")
        if not SYMBOL_PATTERN.match(symbol):
            raise ValueError("Symbol may only contain letters, digits and . _ - = ^")
        return symbol

    def _validate_name(self, name: str) -> str:
        """Validate an asset name."""
        if not name or not isinstance(name, str):
            raise ValueError("Name is required")
        name = name.strip()
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"Name must be at most {MAX_NAME_LENGTH} characters")
        return name

    def _validate_asset_type(self, asset_type: str) -> str:
        """Validate asset type."""
        if not asset_type or asset_type not in VALID_ASSET_TYPES:
            raise ValueError(f"Asset type must be one of: {', '.join(VALID_ASSET_TYPES)}")
        return asset_type

    def _validate_transaction_type(self, tx_type: str) -> str:
        """Validate transaction type."""
        if not tx_type or tx_type not in VALID_TRANSACTION_TYPES:
            raise ValueError(f"Transaction type must be one of: {', '.join(VALID_TRANSACTION_TYPES)}")
        return tx_type

    def _validate_platform(self, platform: Optional[str]) -> Optional[str]:
        """Validate platform name."""
        if platform is None:
            return None
        platform = str(platform).strip()
        if len(platform) > MAX_PLATFORM_LENGTH:
            raise ValueError(f"Platform must be at most {MAX_PLATFORM_LENGTH} characters")
        return platform if platform else None

    def _validate_notes(self, notes: Optional[str]) -> Optional[str]:
        """Validate notes field."""
        if notes is None:
            return None
        notes = str(notes).strip()
        if len(notes) > MAX_NOTES_LENGTH:
            raise ValueError(f"Notes must be at most {MAX_NOTES_LENGTH} characters")
        return notes if notes else None

    def _validate_date(self, date_str: Optional[str]) -> str:
        """Validate an ISO date / datetime string. Defaults to now."""
        if not date_str:
            return datetime.datetime.now().isoformat(timespec='seconds')
        try:
            parsed = datetime.datetime.fromisoformat(str(date_str).strip())
        except ValueError:
            raise ValueError("Date must be in YYYY-MM-DD format")
        if parsed > datetime.datetime.now() + datetime.timedelta(days=1):
            raise ValueError("Transaction date cannot be in the future")
        return str(date_str).strip()

    # ============== Currency Conversion ==============

    def _get_exchange_rate(self, currency: str) -> Optional[float]:
        """Get the multiplier that converts an amount in `currency` to EUR.
        Returns None when no rate can be determined (never guesses a currency).
        """
        if not currency or currency.upper() == 'EUR':
            return 1.0
        currency = currency.upper()

        cached = _fx_cache.get(currency)
        if cached and time.time() - cached[1] < FX_CACHE_TTL_SECONDS:
            return cached[0]

        try:
            hist = yf.Ticker(f'EUR{currency}=X').history(period="5d")
            if not hist.empty:
                exchange_rate = hist['Close'].iloc[-1]
                if exchange_rate and exchange_rate > 0:
                    rate = 1.0 / float(exchange_rate)
                    _fx_cache[currency] = (rate, time.time())
                    return rate
        except Exception as e:
            safe_print(f"Exchange rate fetch failed for {currency}: {e}")

        fallback = FALLBACK_RATES.get(currency)
        if fallback is not None:
            safe_print(f"Using fallback conversion rate for {currency}: {fallback}")
        else:
            safe_print(f"No exchange rate available for {currency}")
        return fallback

    def _convert_to_eur(self, price: float, currency: Optional[str]) -> Optional[float]:
        """Convert a price from the given quote currency to EUR (None if impossible)."""
        if price is None or price <= 0:
            return None
        if currency in MINOR_UNIT_CURRENCIES:
            currency, divisor = MINOR_UNIT_CURRENCIES[currency]
            price = price / divisor
        if not currency or currency.upper() == 'EUR':
            return float(price)
        rate = self._get_exchange_rate(currency)
        if rate is None:
            return None
        return float(price) * rate

    # ============== API Helpers ==============

    def _fetch_with_backoff(self, url: str, max_retries: int = 3, initial_delay: float = 2.0,
                            timeout: int = 10) -> Optional[requests.Response]:
        """Fetch a URL with exponential backoff on 429 (rate limit) responses."""
        delay = initial_delay
        for attempt in range(max_retries):
            try:
                response = requests.get(url, timeout=timeout)
                if response.status_code == 200:
                    return response
                elif response.status_code == 429:
                    safe_print(f"Rate limited (attempt {attempt + 1}/{max_retries}), waiting {delay:.1f}s...")
                    time.sleep(delay)
                    delay *= 2  # exponential backoff
                else:
                    safe_print(f"API error: HTTP {response.status_code} for {url}")
                    return None
            except requests.exceptions.Timeout:
                safe_print(f"Timeout fetching {url} (attempt {attempt + 1}/{max_retries})")
                time.sleep(delay)
                delay *= 2
            except requests.exceptions.RequestException as e:
                safe_print(f"Request failed for {url}: {e}")
                return None
        safe_print(f"All {max_retries} attempts failed for {url}")
        return None

    def _coingecko_get(self, url: str, max_retries: int = 3) -> Optional[requests.Response]:
        """GET a CoinGecko URL, at most one call per COINGECKO_MIN_INTERVAL across all threads."""
        with _coingecko_lock:
            wait = COINGECKO_MIN_INTERVAL - (time.time() - _coingecko_last_call[0])
            if wait > 0:
                time.sleep(wait)
            try:
                return self._fetch_with_backoff(url, max_retries=max_retries, initial_delay=5.0)
            finally:
                _coingecko_last_call[0] = time.time()

    # ============== Asset Operations ==============

    def add_asset(self, symbol: str, name: str, asset_type: str, platform: str = None,
                  fetch_price: bool = True) -> bool:
        """Add a new asset, or update name/type/platform of an existing one.
        Existing transactions, price and watchlist entry are kept.
        """
        self.last_error = None
        try:
            symbol = self._validate_symbol(symbol)
            name = self._validate_name(name)
            asset_type = self._validate_asset_type(asset_type)
            platform = self._validate_platform(platform)
        except ValueError as e:
            return self._fail(str(e))

        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            # Upsert: INSERT OR REPLACE would delete the old row and cascade-delete
            # all of the asset's transactions, history and watchlist entry.
            cursor.execute('''
                INSERT INTO assets (symbol, name, asset_type, platform)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    name = excluded.name,
                    asset_type = excluded.asset_type,
                    platform = COALESCE(excluded.platform, assets.platform)
            ''', (symbol, name, asset_type, platform))
            conn.commit()
            conn.close()
        except Exception as e:
            return self._fail(f"Could not save asset {symbol}: {e}")

        if fetch_price:
            self.update_single_asset_price(symbol, asset_type)
        return True

    def get_asset(self, symbol: str) -> Optional[Dict]:
        """Get a single asset by symbol, or None."""
        try:
            symbol = self._validate_symbol(symbol)
        except ValueError:
            return None
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM assets WHERE symbol = ?", (symbol,)).fetchone()
        conn.close()
        return dict(row) if row else None

    def get_all_assets(self) -> List[Dict]:
        """Get all assets in the database."""
        conn = self._get_connection()
        query = "SELECT * FROM assets ORDER BY symbol"
        df = pd.read_sql_query(query, conn)
        conn.close()
        return df.to_dict('records') if not df.empty else []

    def delete_asset(self, symbol: str) -> bool:
        """Delete an asset and all its related data atomically."""
        self.last_error = None
        try:
            symbol = self._validate_symbol(symbol)
        except ValueError as e:
            return self._fail(str(e))
        if self.get_asset(symbol) is None:
            return self._fail(f"Asset {symbol} not found")

        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            # Use a transaction for atomicity
            cursor.execute("BEGIN")
            try:
                cursor.execute("DELETE FROM transactions WHERE asset_symbol = ?", (symbol,))
                cursor.execute("DELETE FROM price_history WHERE asset_symbol = ?", (symbol,))
                cursor.execute("DELETE FROM watchlist WHERE asset_symbol = ?", (symbol,))
                cursor.execute("DELETE FROM assets WHERE symbol = ?", (symbol,))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            conn.close()
            return True
        except Exception as e:
            return self._fail(f"Could not delete asset {symbol}: {e}")

    # ============== Transaction Operations ==============

    def _get_current_holdings(self, cursor, symbol: str) -> float:
        """Get current net holdings for an asset (buys - sells)."""
        cursor.execute('''
            SELECT COALESCE(SUM(
                CASE WHEN transaction_type = 'buy' THEN amount
                     WHEN transaction_type = 'sell' THEN -amount
                     ELSE 0 END
            ), 0) FROM transactions WHERE asset_symbol = ?
        ''', (symbol,))
        return cursor.fetchone()[0]

    def add_transaction(self, asset_symbol: str, transaction_type: str, amount: float,
                        price_per_unit: float, fees: float = 0.0, platform: str = None,
                        transaction_date: str = None, notes: str = None) -> bool:
        """Add a transaction to the database with full validation."""
        self.last_error = None
        try:
            asset_symbol = self._validate_symbol(asset_symbol)
            transaction_type = self._validate_transaction_type(transaction_type)
            platform = self._validate_platform(platform)
            notes = self._validate_notes(notes)
            transaction_date = self._validate_date(transaction_date)
        except ValueError as e:
            return self._fail(str(e))

        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            return self._fail(f"Amount must be positive, got {amount}")

        if isinstance(price_per_unit, bool) or not isinstance(price_per_unit, (int, float)) or price_per_unit <= 0:
            return self._fail(f"Price per unit must be positive, got {price_per_unit}")

        if fees is None:
            fees = 0.0
        if isinstance(fees, bool) or not isinstance(fees, (int, float)) or fees < 0:
            return self._fail(f"Fees must be non-negative, got {fees}")

        try:
            conn = self._get_connection()
            cursor = conn.cursor()

            # Validate that the asset exists
            cursor.execute("SELECT symbol FROM assets WHERE symbol = ?", (asset_symbol,))
            if not cursor.fetchone():
                conn.close()
                return self._fail(f"Asset {asset_symbol} does not exist. Please add the asset first.")

            # Validate sell does not exceed holdings
            if transaction_type == 'sell':
                current_holdings = self._get_current_holdings(cursor, asset_symbol)
                if amount > current_holdings + HOLDINGS_EPSILON:
                    conn.close()
                    return self._fail(f"Cannot sell {amount:g} {asset_symbol}: only {current_holdings:g} held")

            total_value = amount * price_per_unit

            cursor.execute('''
                INSERT INTO transactions
                (asset_symbol, transaction_type, amount, price_per_unit, total_value, fees, platform, transaction_date, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (asset_symbol, transaction_type, amount, price_per_unit, total_value, fees, platform, transaction_date, notes))

            conn.commit()
            conn.close()
            return True
        except Exception as e:
            return self._fail(f"Could not save transaction: {e}")

    def get_transactions(self, asset_symbol: str = None) -> List[Dict]:
        """Get all transactions or transactions for a specific asset."""
        conn = self._get_connection()

        if asset_symbol:
            try:
                asset_symbol = self._validate_symbol(asset_symbol)
            except ValueError:
                conn.close()
                return []
            query = '''
                SELECT * FROM transactions
                WHERE asset_symbol = ?
                ORDER BY transaction_date DESC
            '''
            df = pd.read_sql_query(query, conn, params=(asset_symbol,))
        else:
            query = '''
                SELECT * FROM transactions
                ORDER BY transaction_date DESC
            '''
            df = pd.read_sql_query(query, conn)

        conn.close()
        return df.to_dict('records') if not df.empty else []

    def delete_transaction(self, transaction_id: int) -> bool:
        """Delete a specific transaction by ID.
        Refuses to delete a buy if that would leave more sold than bought.
        """
        self.last_error = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT asset_symbol, transaction_type, amount FROM transactions WHERE id = ?",
                           (transaction_id,))
            row = cursor.fetchone()
            if row is None:
                conn.close()
                return self._fail(f"Transaction {transaction_id} not found")

            symbol, tx_type, amount = row
            if tx_type == 'buy':
                remaining = self._get_current_holdings(cursor, symbol) - amount
                if remaining < -HOLDINGS_EPSILON:
                    conn.close()
                    return self._fail(f"Cannot delete this buy: later sells of {symbol} would exceed "
                                      f"holdings by {-remaining:g}. Delete those sells first.")

            cursor.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            return self._fail(f"Could not delete transaction {transaction_id}: {e}")

    # ============== Price Updates ==============

    def update_asset_prices(self) -> Dict[str, bool]:
        """Update all asset prices using yfinance and CoinGecko APIs."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT symbol, asset_type FROM assets")
        assets = cursor.fetchall()
        conn.close()

        results = {}
        crypto_count = 0

        for symbol, asset_type in assets:
            if asset_type == 'crypto':
                crypto_count += 1
                if crypto_count > 1:
                    safe_print(f"Waiting to avoid rate limits... ({crypto_count} crypto assets)")
                    time.sleep(2)

            results[symbol] = self.update_single_asset_price(symbol, asset_type)

        # Clean up old price history
        self._cleanup_price_history()

        # Pick up new dividend payouts (at most once a day per asset)
        self.sync_all_dividends()

        return results

    def update_single_asset_price(self, symbol: str, asset_type: str = None) -> bool:
        """Update price for a single asset based on its type."""
        try:
            price = None

            if asset_type == 'crypto':
                price = self._fetch_crypto_price(symbol)
            else:
                price = self._fetch_stock_price(symbol)

            if price is not None and price > 0:
                self._save_price(symbol, price)
                return True
            self.last_error = f"No price found for {symbol}"

        except Exception as e:
            self.last_error = f"Price update for {symbol} failed: {e}"
            safe_print(self.last_error)

        return False

    def _fetch_crypto_price(self, symbol: str) -> Optional[float]:
        """Fetch cryptocurrency price from CoinGecko API in EUR."""
        crypto_map = self.get_available_crypto_symbols()
        if symbol not in crypto_map:
            safe_print(f"No CoinGecko mapping for {symbol}")
            return None

        coin_id = crypto_map[symbol]
        url = f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=eur"
        response = self._coingecko_get(url)
        if response is not None:
            data = response.json()
            if coin_id in data and 'eur' in data[coin_id]:
                return data[coin_id]['eur']
            else:
                safe_print(f"Unexpected CoinGecko response for {symbol}")
        return None

    def _fetch_stock_price(self, symbol: str) -> Optional[float]:
        """Fetch stock/ETF/bond/commodity price via yfinance, converted to EUR."""
        try:
            ticker = yf.Ticker(symbol)
            currency = ticker.info.get('currency')

            # Try historical data first
            hist = ticker.history(period="1d")
            if not hist.empty:
                price_original = hist['Close'].iloc[-1]
                if price_original is not None and price_original > 0:
                    return self._convert_to_eur(float(price_original), currency)

            # Fallback to ticker info
            info = ticker.info
            price_raw = None
            for key in ('currentPrice', 'regularMarketPrice', 'bid'):
                val = info.get(key)
                if val is not None and val > 0:
                    price_raw = val
                    break

            if price_raw is not None:
                return self._convert_to_eur(price_raw, currency)

        except Exception as e:
            safe_print(f"Error fetching stock/ETF price for {symbol}: {e}")
        return None

    def _save_price(self, symbol: str, price: float):
        """Save updated price to the database."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE assets SET current_price = ?, last_updated = CURRENT_TIMESTAMP
            WHERE symbol = ?
        ''', (price, symbol))
        cursor.execute('''
            INSERT INTO price_history (asset_symbol, price) VALUES (?, ?)
        ''', (symbol, price))
        conn.commit()
        conn.close()

    def _cleanup_price_history(self):
        """Remove price history older than the retention period."""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cutoff = (datetime.datetime.now() - datetime.timedelta(days=PRICE_HISTORY_RETENTION_DAYS)).isoformat()
            cursor.execute("DELETE FROM price_history WHERE date < ?", (cutoff,))
            deleted = cursor.rowcount
            conn.commit()
            conn.close()
            if deleted > 0:
                safe_print(f"Cleaned up {deleted} old price history records")
        except Exception as e:
            safe_print(f"Error cleaning up price history: {e}")

    def update_asset_values_manually(self, symbol: str, price: float) -> bool:
        """Manually update the value of an asset."""
        self.last_error = None
        try:
            symbol = self._validate_symbol(symbol)
        except ValueError as e:
            return self._fail(str(e))

        if isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0:
            return self._fail(f"Price must be positive, got {price}")

        if self.get_asset(symbol) is None:
            return self._fail(f"Asset {symbol} not found")

        try:
            self._save_price(symbol, float(price))
            return True
        except Exception as e:
            return self._fail(f"Could not update price for {symbol}: {e}")

    # ============== Crypto Symbols ==============

    def get_available_crypto_symbols(self) -> Dict[str, str]:
        """Fetch available cryptocurrency symbols and their CoinGecko IDs from API."""
        # Return cache if still valid
        cached, ts = _crypto_cache['map'], _crypto_cache['timestamp']
        if cached is not None and ts is not None and time.time() - ts < CRYPTO_CACHE_TTL_SECONDS:
            return cached

        try:
            safe_print("Fetching available cryptocurrency symbols from CoinGecko API...")
            url = "https://api.coingecko.com/api/v3/coins/list"
            response = self._fetch_with_backoff(url, max_retries=2, initial_delay=3.0)
            if response is not None:
                coins = response.json()

                # Start with priority mapping
                crypto_map = PRIORITY_CRYPTO_MAPPING.copy()

                # Add other coins, but don't override priority ones
                for coin in coins:
                    sym = coin['symbol'].upper()
                    if (len(sym) <= 10 and sym.isalnum() and sym not in crypto_map):
                        crypto_map[sym] = coin['id']

                _crypto_cache['map'] = crypto_map
                _crypto_cache['timestamp'] = time.time()
                safe_print(f"Successfully fetched {len(crypto_map)} cryptocurrency symbols")
                return crypto_map
        except Exception as e:
            safe_print(f"Error fetching crypto symbols from API: {e}")

        # Fallback to priority list
        safe_print("Using fallback cryptocurrency list")
        return PRIORITY_CRYPTO_MAPPING.copy()

    # ============== Market History (charts) ==============

    def get_market_history(self, symbol: str, range_key: str = '1y') -> Optional[Dict]:
        """Price history in EUR for a chart range ('1d', '1w', '1m', '1y').

        Uses Yahoo Finance (stocks, ETFs, ...) or CoinGecko (crypto); falls back to the
        prices stored by refreshes when no market data is available.
        Returns {'symbol', 'range', 'source', 'points': [[epoch_ms, price_eur], ...]},
        or None if the asset does not exist / the range is invalid (see last_error).
        """
        self.last_error = None
        if range_key not in HISTORY_RANGES:
            self._fail(f"Range must be one of: {', '.join(HISTORY_RANGES)}")
            return None
        asset = self.get_asset(symbol)
        if asset is None:
            self._fail(f"Asset {symbol} not found")
            return None
        symbol = asset['symbol']
        spec = HISTORY_RANGES[range_key]
        key = (symbol, range_key)

        with _history_lock:
            cached = _history_cache.get(key)
        if cached and time.time() < cached[0]:
            return cached[1]

        points, source = [], None
        try:
            if asset['asset_type'] == 'crypto':
                # Yahoo lists major coins in EUR (BTC-EUR) without CoinGecko's tight rate limit
                points = self._fetch_stock_history(f'{symbol}-EUR', spec['yf_period'], spec['yf_interval'])
                source = 'yahoo'
                if len(points) < 2:
                    points = self._fetch_crypto_history(symbol, spec['cg_days'])
                    source = 'coingecko'
            else:
                points = self._fetch_stock_history(symbol, spec['yf_period'], spec['yf_interval'])
                source = 'yahoo'
        except Exception as e:
            safe_print(f"History fetch failed for {symbol} ({range_key}): {e}")
            points = []

        ttl = spec['ttl']
        if len(points) < 2:
            points = self._local_history(symbol, spec['days'])
            source = 'local'
            ttl = 120   # don't keep a fallback for long: market data may come back

        payload = {'symbol': symbol, 'range': range_key, 'source': source,
                   'points': self._downsample(points, MAX_HISTORY_POINTS)}
        with _history_lock:
            _history_cache[key] = (time.time() + ttl, payload)
        return payload

    def _fetch_stock_history(self, symbol: str, period: str, interval: str) -> List[List[float]]:
        """Yahoo Finance history converted to EUR (at today's exchange rate)."""
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period=period, interval=interval)
        if hist is None or hist.empty:
            return []
        try:
            currency = ticker.fast_info['currency']
        except Exception:
            currency = (ticker.info or {}).get('currency')

        divisor = 1.0
        if currency in MINOR_UNIT_CURRENCIES:
            currency, divisor = MINOR_UNIT_CURRENCIES[currency]
        rate = 1.0 if not currency or currency.upper() == 'EUR' else self._get_exchange_rate(currency)
        if rate is None:
            return []

        points = []
        for ts, close in hist['Close'].items():
            if close is None or pd.isna(close) or close <= 0:
                continue
            points.append([int(pd.Timestamp(ts).timestamp() * 1000), round(float(close) / divisor * rate, 8)])
        return points

    def _fetch_crypto_history(self, symbol: str, days: int) -> List[List[float]]:
        """CoinGecko market chart in EUR."""
        crypto_map = self.get_available_crypto_symbols()
        coin_id = crypto_map.get(symbol)
        if not coin_id:
            return []
        url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=eur&days={days}"
        response = self._coingecko_get(url, max_retries=1)   # charts: fail fast, fall back to local
        if response is None:
            return []
        prices = response.json().get('prices') or []
        return [[int(t), float(v)] for t, v in prices if v is not None and v > 0]

    def _local_history(self, symbol: str, days: int) -> List[List[float]]:
        """Prices recorded by refreshes / manual updates within the last `days` days."""
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT date, price FROM price_history WHERE asset_symbol = ? AND date >= ? ORDER BY date ASC",
            (symbol, cutoff)).fetchall()
        conn.close()
        points = []
        for date_str, price in rows:
            try:
                dt = datetime.datetime.fromisoformat(str(date_str))
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)   # CURRENT_TIMESTAMP is UTC
            points.append([int(dt.timestamp() * 1000), float(price)])
        return points

    @staticmethod
    def _downsample(points: List[List[float]], max_points: int) -> List[List[float]]:
        """Keep at most max_points evenly spaced points (always keeps the last one)."""
        if len(points) <= max_points:
            return points
        step = len(points) / max_points
        sampled = [points[int(i * step)] for i in range(max_points - 1)]
        sampled.append(points[-1])
        return sampled

    # ============== Dividends ==============

    def sync_dividends(self, symbol: str) -> bool:
        """Fetch the dividend history of one asset from Yahoo Finance and store it.

        Crypto never pays dividends; accumulating funds simply have no events.
        Returns False (see last_error) when the data could not be fetched.
        """
        asset = self.get_asset(symbol)
        if asset is None:
            return self._fail(f"Asset {symbol} not found")
        symbol = asset['symbol']
        events = []
        if asset['asset_type'] != 'crypto':
            try:
                ticker = yf.Ticker(symbol)
                divs = ticker.dividends
                if divs is not None and not divs.empty:
                    try:
                        currency = ticker.fast_info['currency']
                    except Exception:
                        currency = (ticker.info or {}).get('currency')
                    events = self._dividend_events_in_eur(divs, currency)
                    if events is None:
                        return self._fail(f"No exchange rate for {symbol}'s dividend currency ({currency})")
            except Exception as e:
                return self._fail(f"Could not fetch dividends for {symbol}: {e}")

        conn = self._get_connection()
        conn.executemany('''
            INSERT INTO dividend_events (asset_symbol, ex_date, amount_per_share, currency, fx_to_eur)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(asset_symbol, ex_date) DO UPDATE SET
                amount_per_share = excluded.amount_per_share,
                currency = excluded.currency,
                fx_to_eur = excluded.fx_to_eur
        ''', [(symbol, *e) for e in events])
        conn.execute("UPDATE assets SET dividends_synced_at = CURRENT_TIMESTAMP WHERE symbol = ?", (symbol,))
        conn.commit()
        conn.close()
        return True

    def _dividend_events_in_eur(self, divs: 'pd.Series', currency: Optional[str]) -> Optional[List[tuple]]:
        """(ex_date, amount_per_share, currency, fx_to_eur) rows; fx at the ex-date."""
        divisor, major = 1.0, currency
        if currency in MINOR_UNIT_CURRENCIES:
            major, divisor = MINOR_UNIT_CURRENCIES[currency]
        fx_series = None
        if major and major.upper() != 'EUR':
            fx_series = self._get_fx_history(major.upper())
            current = self._get_exchange_rate(major)
            if fx_series is None and current is None:
                return None

        rows = []
        for ts, amount in divs.items():
            if amount is None or pd.isna(amount) or amount <= 0:
                continue
            ex_date = pd.Timestamp(ts).strftime('%Y-%m-%d')
            fx = 1.0
            if major and major.upper() != 'EUR':
                fx = None
                if fx_series is not None:
                    quote = fx_series.asof(pd.Timestamp(ex_date))   # last close on or before ex-date
                    if pd.isna(quote) and len(fx_series):
                        quote = fx_series.iloc[0]                   # ex-date before the FX history
                    if quote and not pd.isna(quote) and quote > 0:
                        fx = 1.0 / float(quote)
                if fx is None:
                    fx = current
            rows.append((ex_date, float(amount), currency, fx / divisor))
        return rows

    def _get_fx_history(self, currency: str) -> Optional['pd.Series']:
        """Daily EUR{CUR}=X closes (units of CUR per EUR), indexed by naive date."""
        cached = _fx_history_cache.get(currency)
        if cached and time.time() - cached[0] < DIVIDEND_SYNC_MAX_AGE_SECONDS:
            return cached[1]
        try:
            hist = yf.Ticker(f'EUR{currency}=X').history(period='max', interval='1d')
        except Exception as e:
            safe_print(f"FX history fetch failed for {currency}: {e}")
            return None
        if hist is None or hist.empty:
            return None
        series = hist['Close'].dropna()
        series = series[series > 0]
        idx = pd.DatetimeIndex(series.index)
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        series.index = idx.normalize()
        series = series[~series.index.duplicated(keep='last')].sort_index()
        _fx_history_cache[currency] = (time.time(), series)
        return series

    def sync_all_dividends(self, force: bool = False) -> Dict[str, bool]:
        """Sync dividends of all non-crypto assets with transactions (stale ones only unless force)."""
        conn = self._get_connection()
        rows = conn.execute('''
            SELECT a.symbol, a.dividends_synced_at FROM assets a
            WHERE a.asset_type != 'crypto'
              AND EXISTS (SELECT 1 FROM transactions t WHERE t.asset_symbol = a.symbol)
        ''').fetchall()
        conn.close()
        results = {}
        now = datetime.datetime.now(datetime.timezone.utc)
        for symbol, synced_at in rows:
            if not force and synced_at:
                try:
                    last = datetime.datetime.fromisoformat(str(synced_at)).replace(tzinfo=datetime.timezone.utc)
                    if (now - last).total_seconds() < DIVIDEND_SYNC_MAX_AGE_SECONDS:
                        continue
                except ValueError:
                    pass
            results[symbol] = self.sync_dividends(symbol)
        return results

    def get_dividend_payouts(self, symbol: str = None) -> List[Dict]:
        """Dividends received: per ex-date event, shares held before the ex-date x payout.

        gross_eur = shares x amount_per_share x fx_to_eur; tax_eur = gross x tax rate; net = gross - tax.
        Newest first. Recomputed from transactions on every call, so backdated trades count.
        """
        rate = self.get_settings()['dividend_tax_rate'] / 100.0
        today = datetime.date.today().isoformat()
        conn = self._get_connection()
        params = [today]
        where = "WHERE ex_date <= ?"
        if symbol:
            where += " AND asset_symbol = ?"
            params.append(symbol.strip().upper())
        events = conn.execute(f'''
            SELECT asset_symbol, ex_date, amount_per_share, currency, fx_to_eur
            FROM dividend_events {where} ORDER BY asset_symbol, ex_date
        ''', params).fetchall()
        tx_where = "WHERE transaction_type IN ('buy', 'sell')"
        tx_params = []
        if symbol:
            tx_where += " AND asset_symbol = ?"
            tx_params.append(symbol.strip().upper())
        trades = conn.execute(f'''
            SELECT asset_symbol, substr(transaction_date, 1, 10), transaction_type, amount
            FROM transactions {tx_where} ORDER BY asset_symbol, transaction_date
        ''', tx_params).fetchall()
        names = dict(conn.execute("SELECT symbol, name FROM assets").fetchall())
        conn.close()

        by_symbol: Dict[str, List[tuple]] = {}
        for sym, date, tx_type, amount in trades:
            by_symbol.setdefault(sym, []).append((date, amount if tx_type == 'buy' else -amount))

        payouts = []
        for sym, ex_date, per_share, currency, fx in events:
            shares = sum(qty for date, qty in by_symbol.get(sym, ()) if date < ex_date)
            if shares <= HOLDINGS_EPSILON:
                continue
            gross = round(shares * per_share * fx, 2)
            tax = round(gross * rate, 2)          # net = gross - tax exactly, in cents
            payouts.append({
                'asset_symbol': sym, 'asset_name': names.get(sym, sym), 'ex_date': ex_date,
                'shares': shares, 'amount_per_share': per_share, 'currency': currency,
                'gross_eur': gross, 'tax_eur': tax, 'net_eur': round(gross - tax, 2),
            })
        payouts.sort(key=lambda p: (p['ex_date'], p['asset_symbol']), reverse=True)
        return payouts

    def get_income_summary(self) -> Dict:
        """Dividend and fee totals over all assets, including closed positions."""
        payouts = self.get_dividend_payouts()
        conn = self._get_connection()
        fees = conn.execute("SELECT COALESCE(SUM(total_value + fees), 0) FROM transactions "
                            "WHERE transaction_type = 'fee'").fetchone()[0]
        conn.close()
        by_year: Dict[str, float] = {}
        for p in payouts:
            year = p['ex_date'][:4]
            by_year[year] = round(by_year.get(year, 0.0) + p['net_eur'], 2)
        return {
            'dividends_net': round(sum(p['net_eur'] for p in payouts), 2),
            'dividends_gross': round(sum(p['gross_eur'] for p in payouts), 2),
            'tax': round(sum(p['tax_eur'] for p in payouts), 2),
            'fees': round(float(fees), 2),
            'tax_rate': self.get_settings()['dividend_tax_rate'],
            'by_year': by_year,
        }

    # ============== Portfolio ==============

    def get_portfolio_summary(self) -> List[Dict]:
        """Get a summary of currently held positions with P&L.

        total_invested  = buys (incl. fees) - sell proceeds (after fees)
        dividends       = automatic dividend payouts, net of tax (see get_dividend_payouts)
        other_fees      = standalone fee transactions (incl. their fees)
        profit_loss     = current_value + dividends - other_fees - total_invested
        """
        conn = self._get_connection()

        query = '''
            SELECT
                a.symbol, a.name, a.asset_type, a.platform, a.current_price, a.last_updated,
                COALESCE(SUM(CASE WHEN t.transaction_type = 'buy' THEN t.amount
                                 WHEN t.transaction_type = 'sell' THEN -t.amount
                                 ELSE 0 END), 0) as total_amount,
                COALESCE(SUM(CASE WHEN t.transaction_type = 'buy' THEN t.total_value + t.fees
                                 WHEN t.transaction_type = 'sell' THEN -(t.total_value - t.fees)
                                 ELSE 0 END), 0) as total_invested,
                COALESCE(SUM(CASE WHEN t.transaction_type = 'fee' THEN t.total_value + t.fees
                                 ELSE 0 END), 0) as other_fees
            FROM assets a
            LEFT JOIN transactions t ON a.symbol = t.asset_symbol
            GROUP BY a.symbol, a.name, a.asset_type, a.platform, a.current_price, a.last_updated
            HAVING total_amount > ?
        '''

        df = pd.read_sql_query(query, conn, params=(HOLDINGS_EPSILON,))
        conn.close()

        if df.empty:
            return []

        net_by_symbol: Dict[str, float] = {}
        for p in self.get_dividend_payouts():
            net_by_symbol[p['asset_symbol']] = net_by_symbol.get(p['asset_symbol'], 0.0) + p['net_eur']
        df['dividends'] = df['symbol'].map(lambda sym: round(net_by_symbol.get(sym, 0.0), 2))
        df['current_value'] = df['total_amount'] * df['current_price']
        df['has_price'] = df['current_price'] > 0
        df['profit_loss'] = df['current_value'] + df['dividends'] - df['other_fees'] - df['total_invested']
        df['profit_loss_percent'] = df.apply(
            lambda row: round((row['profit_loss'] / row['total_invested']) * 100, 2)
            if row['total_invested'] > 0 else 0.0,
            axis=1
        )
        return df.to_dict('records')

    # ============== Price History ==============

    def get_price_history(self, asset_symbol: str = None) -> List[Dict]:
        """Get price history for all assets or a specific asset."""
        conn = self._get_connection()

        if asset_symbol:
            try:
                asset_symbol = self._validate_symbol(asset_symbol)
            except ValueError:
                conn.close()
                return []
            query = '''
                SELECT * FROM price_history
                WHERE asset_symbol = ?
                ORDER BY date ASC
            '''
            df = pd.read_sql_query(query, conn, params=(asset_symbol,))
        else:
            query = '''
                SELECT ph.*, a.name as asset_name FROM price_history ph
                JOIN assets a ON ph.asset_symbol = a.symbol
                ORDER BY ph.date ASC
            '''
            df = pd.read_sql_query(query, conn)

        conn.close()
        return df.to_dict('records') if not df.empty else []

    # ============== Watchlist ==============

    def add_to_watchlist(self, symbol: str, notes: str = None) -> bool:
        """Add an asset to the watchlist."""
        self.last_error = None
        try:
            symbol = self._validate_symbol(symbol)
            notes = self._validate_notes(notes)
        except ValueError as e:
            return self._fail(str(e))

        try:
            conn = self._get_connection()
            cursor = conn.cursor()

            cursor.execute("SELECT symbol FROM assets WHERE symbol = ?", (symbol,))
            if not cursor.fetchone():
                conn.close()
                return self._fail(f"Asset {symbol} does not exist. Please add the asset first.")

            cursor.execute('''
                INSERT INTO watchlist (asset_symbol, notes) VALUES (?, ?)
                ON CONFLICT(asset_symbol) DO UPDATE SET notes = COALESCE(excluded.notes, watchlist.notes)
            ''', (symbol, notes))

            conn.commit()
            conn.close()
            return True
        except Exception as e:
            return self._fail(f"Could not add {symbol} to watchlist: {e}")

    def remove_from_watchlist(self, symbol: str) -> bool:
        """Remove an asset from the watchlist."""
        self.last_error = None
        try:
            symbol = self._validate_symbol(symbol)
        except ValueError as e:
            return self._fail(str(e))

        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM watchlist WHERE asset_symbol = ?", (symbol,))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            return self._fail(f"Could not remove {symbol} from watchlist: {e}")

    def get_watchlist(self) -> List[Dict]:
        """Get all assets in the watchlist with current prices."""
        conn = self._get_connection()

        query = '''
            SELECT
                a.symbol, a.name, a.asset_type, a.platform, a.current_price, a.last_updated,
                w.added_date, w.notes as watchlist_notes
            FROM watchlist w
            JOIN assets a ON w.asset_symbol = a.symbol
            ORDER BY w.added_date DESC
        '''
        df = pd.read_sql_query(query, conn)

        conn.close()
        return df.to_dict('records') if not df.empty else []

    def is_in_watchlist(self, symbol: str) -> bool:
        """Check if an asset is in the watchlist."""
        try:
            symbol = self._validate_symbol(symbol)
        except ValueError:
            return False

        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM watchlist WHERE asset_symbol = ?", (symbol,))
        result = cursor.fetchone() is not None
        conn.close()
        return result

    # ============== Search ==============

    def search_available_assets(self, query: str, asset_type: str = None) -> List[Dict]:
        """Search for available assets from APIs based on query."""
        results = []
        query_upper = query.upper()
        query_lower = query.lower()

        # Search cryptocurrencies
        if asset_type is None or asset_type == 'crypto':
            crypto_map = self.get_available_crypto_symbols()
            for symbol, coin_id in crypto_map.items():
                if query_upper in symbol or query_lower in coin_id:
                    results.append({
                        'symbol': symbol,
                        'name': coin_id.replace('-', ' ').title(),
                        'asset_type': 'crypto',
                        'source': 'coingecko'
                    })

        # Exact symbol matches first, then shorter symbols, so "BTC" ranks above "BTCST"
        results.sort(key=lambda r: (r['symbol'] != query_upper, len(r['symbol'])))
        results = results[:25]

        # Stocks, ETFs, bonds, commodities via Yahoo Finance search (by name or ticker)
        if asset_type is None or asset_type in ('stock', 'etf', 'bond', 'commodity'):
            quote_types = {'EQUITY': 'stock', 'ETF': 'etf', 'MUTUALFUND': 'etf', 'FUTURE': 'commodity'}
            try:
                quotes = yf.Search(query, max_results=15, news_count=0).quotes
                yahoo_results = []
                for q in quotes:
                    q_type = quote_types.get(q.get('quoteType'))
                    sym = q.get('symbol')
                    if not q_type or not sym or not SYMBOL_PATTERN.match(sym):
                        continue
                    if asset_type and q_type != asset_type:
                        continue
                    name = q.get('longname') or q.get('shortname') or sym
                    exchange = q.get('exchDisp') or q.get('exchange')
                    yahoo_results.append({
                        'symbol': sym.upper(),
                        'name': name[:MAX_NAME_LENGTH],
                        'asset_type': q_type,
                        'exchange': exchange,
                        'source': 'yfinance'
                    })
                results = yahoo_results + results
            except Exception as e:
                safe_print(f"Yahoo Finance search failed for '{query}': {e}")

        # Exact symbol matches on top (stable sort) – but only for Yahoo tickers and
        # well-known coins, so an obscure token named "APPLE" doesn't beat Apple Inc.
        def exact(r):
            return r['symbol'] == query_upper and (r['source'] == 'yfinance' or r['symbol'] in PRIORITY_CRYPTO_MAPPING)
        results.sort(key=lambda r: not exact(r))
        return results[:50]

    def get_popular_assets(self) -> List[Dict]:
        """Get a list of popular assets for quick selection."""
        return [
            # Popular Stocks
            {'symbol': 'AAPL', 'name': 'Apple Inc.', 'asset_type': 'stock'},
            {'symbol': 'MSFT', 'name': 'Microsoft Corporation', 'asset_type': 'stock'},
            {'symbol': 'GOOGL', 'name': 'Alphabet Inc.', 'asset_type': 'stock'},
            {'symbol': 'AMZN', 'name': 'Amazon.com Inc.', 'asset_type': 'stock'},
            {'symbol': 'TSLA', 'name': 'Tesla Inc.', 'asset_type': 'stock'},
            {'symbol': 'NVDA', 'name': 'NVIDIA Corporation', 'asset_type': 'stock'},
            {'symbol': 'META', 'name': 'Meta Platforms Inc.', 'asset_type': 'stock'},
            # Popular ETFs
            {'symbol': 'VWCE.DE', 'name': 'Vanguard FTSE All-World UCITS ETF', 'asset_type': 'etf'},
            {'symbol': 'SPY', 'name': 'SPDR S&P 500 ETF Trust', 'asset_type': 'etf'},
            {'symbol': 'QQQ', 'name': 'Invesco QQQ Trust', 'asset_type': 'etf'},
            {'symbol': 'VTI', 'name': 'Vanguard Total Stock Market ETF', 'asset_type': 'etf'},
            {'symbol': 'IWDA.AS', 'name': 'iShares Core MSCI World UCITS ETF', 'asset_type': 'etf'},
            # Popular Cryptos
            {'symbol': 'BTC', 'name': 'Bitcoin', 'asset_type': 'crypto'},
            {'symbol': 'ETH', 'name': 'Ethereum', 'asset_type': 'crypto'},
            {'symbol': 'SOL', 'name': 'Solana', 'asset_type': 'crypto'},
            {'symbol': 'ADA', 'name': 'Cardano', 'asset_type': 'crypto'},
            {'symbol': 'DOT', 'name': 'Polkadot', 'asset_type': 'crypto'},
            {'symbol': 'AVAX', 'name': 'Avalanche', 'asset_type': 'crypto'},
            {'symbol': 'MATIC', 'name': 'Polygon', 'asset_type': 'crypto'},
            {'symbol': 'LINK', 'name': 'Chainlink', 'asset_type': 'crypto'},
        ]
