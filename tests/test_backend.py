#!/usr/bin/env python3
"""
Unit tests for the Investment Portfolio Tracker backend.
All external API calls (yfinance, CoinGecko) are mocked.
"""

import unittest
import tempfile
import os
import sqlite3
import datetime
import time
from unittest.mock import patch, MagicMock
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import backend
from backend import (
    InvestmentTracker,
    VALID_ASSET_TYPES,
    VALID_TRANSACTION_TYPES,
    PRIORITY_CRYPTO_MAPPING,
)


def _make_tracker():
    """Create a tracker with a temp database and mocked price update."""
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.db')
    tmp.close()
    with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
        tracker = InvestmentTracker(tmp.name)
    return tracker, tmp.name


class TestDatabaseInitialization(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    def test_tables_created(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cur.fetchall()}
        conn.close()
        for t in ('assets', 'transactions', 'price_history', 'watchlist'):
            self.assertIn(t, tables)

    def test_indexes_created(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='index'")
        indexes = {row[0] for row in cur.fetchall()}
        conn.close()
        for idx in ('idx_transactions_asset', 'idx_price_history_asset',
                     'idx_price_history_date', 'idx_watchlist_asset'):
            self.assertIn(idx, indexes)

    def test_foreign_keys_enabled(self):
        conn = self.tracker._get_connection()
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys")
        self.assertEqual(cur.fetchone()[0], 1)
        conn.close()


class TestInputValidation(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    def test_validate_symbol_valid(self):
        self.assertEqual(self.tracker._validate_symbol('aapl'), 'AAPL')
        self.assertEqual(self.tracker._validate_symbol('VWCE.DE'), 'VWCE.DE')
        self.assertEqual(self.tracker._validate_symbol('BTC-USD'), 'BTC-USD')

    def test_validate_symbol_empty(self):
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol('')
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol(None)

    def test_validate_symbol_too_long(self):
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol('A' * 21)

    def test_validate_symbol_bad_chars(self):
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol('AA PL')
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol('AA/PL')
        with self.assertRaises(ValueError):
            self.tracker._validate_symbol('../etc')

    def test_validate_name(self):
        self.assertEqual(self.tracker._validate_name('Apple Inc.'), 'Apple Inc.')
        with self.assertRaises(ValueError):
            self.tracker._validate_name('')
        with self.assertRaises(ValueError):
            self.tracker._validate_name('A' * 101)

    def test_validate_asset_type(self):
        for t in VALID_ASSET_TYPES:
            self.assertEqual(self.tracker._validate_asset_type(t), t)
        with self.assertRaises(ValueError):
            self.tracker._validate_asset_type('invalid')

    def test_validate_transaction_type(self):
        for t in VALID_TRANSACTION_TYPES:
            self.assertEqual(self.tracker._validate_transaction_type(t), t)
        with self.assertRaises(ValueError):
            self.tracker._validate_transaction_type('invalid')

    def test_validate_platform_optional(self):
        self.assertIsNone(self.tracker._validate_platform(None))
        self.assertIsNone(self.tracker._validate_platform(''))
        self.assertEqual(self.tracker._validate_platform('Binance'), 'Binance')

    def test_validate_notes_optional(self):
        self.assertIsNone(self.tracker._validate_notes(None))
        self.assertIsNone(self.tracker._validate_notes(''))
        self.assertEqual(self.tracker._validate_notes('Some note'), 'Some note')
        with self.assertRaises(ValueError):
            self.tracker._validate_notes('N' * 501)


class TestAssetOperations(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    @patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True)
    def test_add_asset(self, mock_price):
        self.assertTrue(self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock', 'IB'))
        assets = self.tracker.get_all_assets()
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]['symbol'], 'AAPL')
        self.assertEqual(assets[0]['asset_type'], 'stock')

    @patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True)
    def test_add_asset_normalizes_symbol(self, mock_price):
        self.assertTrue(self.tracker.add_asset('aapl', 'Apple Inc.', 'stock'))
        assets = self.tracker.get_all_assets()
        self.assertEqual(assets[0]['symbol'], 'AAPL')

    @patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True)
    def test_add_asset_invalid_type(self, mock_price):
        self.assertFalse(self.tracker.add_asset('AAPL', 'Apple', 'invalid_type'))

    @patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True)
    def test_delete_asset_cascades(self, mock_price):
        self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock')
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.tracker.add_to_watchlist('AAPL')
        self.assertTrue(self.tracker.delete_asset('AAPL'))
        self.assertEqual(len(self.tracker.get_all_assets()), 0)
        self.assertEqual(len(self.tracker.get_transactions()), 0)
        self.assertEqual(len(self.tracker.get_watchlist()), 0)

    @patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True)
    def test_get_all_assets_empty(self, mock_price):
        self.assertEqual(self.tracker.get_all_assets(), [])


class TestTransactionOperations(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
            self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock')
            self.tracker.add_asset('BTC', 'Bitcoin', 'crypto')

    def tearDown(self):
        os.unlink(self.db_path)

    def test_add_buy_transaction(self):
        self.assertTrue(self.tracker.add_transaction('AAPL', 'buy', 10, 150.0, 5.0, 'IB'))
        txns = self.tracker.get_transactions()
        self.assertEqual(len(txns), 1)
        self.assertEqual(txns[0]['amount'], 10.0)
        self.assertAlmostEqual(txns[0]['total_value'], 1500.0)

    def test_add_sell_transaction(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.assertTrue(self.tracker.add_transaction('AAPL', 'sell', 5, 160.0))

    def test_sell_more_than_held_rejected(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.assertFalse(self.tracker.add_transaction('AAPL', 'sell', 11, 160.0))

    def test_sell_without_holdings_rejected(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'sell', 1, 160.0))

    def test_sell_exact_holdings_allowed(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.assertTrue(self.tracker.add_transaction('AAPL', 'sell', 10, 160.0))

    def test_transaction_nonexistent_asset(self):
        self.assertFalse(self.tracker.add_transaction('NOPE', 'buy', 1, 100.0))

    def test_transaction_invalid_amount(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', -5, 150.0))
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 0, 150.0))

    def test_transaction_invalid_price(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 10, 0))
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 10, -5))

    def test_transaction_negative_fees_rejected(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 10, 150.0, -1))

    def test_transaction_with_date_and_notes(self):
        self.assertTrue(self.tracker.add_transaction(
            'AAPL', 'buy', 10, 150.0, 5.0, 'IB', '2024-01-15', 'Test note'
        ))
        txns = self.tracker.get_transactions()
        self.assertEqual(txns[0]['notes'], 'Test note')

    def test_get_transactions_by_asset(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.tracker.add_transaction('BTC', 'buy', 1, 50000.0)
        apple_txns = self.tracker.get_transactions('AAPL')
        self.assertEqual(len(apple_txns), 1)
        self.assertEqual(apple_txns[0]['asset_symbol'], 'AAPL')

    def test_delete_transaction(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        txns = self.tracker.get_transactions()
        self.assertTrue(self.tracker.delete_transaction(txns[0]['id']))
        self.assertEqual(len(self.tracker.get_transactions()), 0)

    def test_fee_transaction_and_manual_dividend_rejected(self):
        self.assertTrue(self.tracker.add_transaction('AAPL', 'fee', 1, 10.0))
        self.assertFalse(self.tracker.add_transaction('AAPL', 'dividend', 50, 1.0))
        self.assertIn('buy, sell, fee', self.tracker.last_error)
        self.assertEqual(len(self.tracker.get_transactions()), 1)


class TestPortfolioSummary(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
            self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock')
            self.tracker.add_asset('BTC', 'Bitcoin', 'crypto')

    def tearDown(self):
        os.unlink(self.db_path)

    def test_empty_portfolio(self):
        self.assertEqual(self.tracker.get_portfolio_summary(), [])

    def test_portfolio_pnl_calculation(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0, 5.0)
        self.tracker._save_price('AAPL', 160.0)
        portfolio = self.tracker.get_portfolio_summary()
        self.assertEqual(len(portfolio), 1)
        a = portfolio[0]
        self.assertEqual(a['symbol'], 'AAPL')
        self.assertEqual(a['total_amount'], 10.0)
        self.assertAlmostEqual(a['total_invested'], 1505.0)
        self.assertAlmostEqual(a['current_value'], 1600.0)
        self.assertAlmostEqual(a['profit_loss'], 95.0)

    def test_portfolio_buy_and_sell(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0, 5.0)
        self.tracker.add_transaction('AAPL', 'sell', 4, 160.0, 3.0)
        self.tracker._save_price('AAPL', 170.0)
        portfolio = self.tracker.get_portfolio_summary()
        self.assertEqual(portfolio[0]['total_amount'], 6.0)
        self.assertAlmostEqual(portfolio[0]['total_invested'], 868.0)

    def test_portfolio_excludes_zero_holdings(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.tracker.add_transaction('AAPL', 'sell', 10, 160.0)
        self.assertEqual(len(self.tracker.get_portfolio_summary()), 0)

    def test_multiple_assets(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 150.0)
        self.tracker.add_transaction('BTC', 'buy', 0.5, 50000.0)
        self.tracker._save_price('AAPL', 160.0)
        self.tracker._save_price('BTC', 55000.0)
        portfolio = self.tracker.get_portfolio_summary()
        self.assertEqual(len(portfolio), 2)


class TestWatchlist(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
            self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock')
            self.tracker.add_asset('BTC', 'Bitcoin', 'crypto')

    def tearDown(self):
        os.unlink(self.db_path)

    def test_add_to_watchlist(self):
        self.assertTrue(self.tracker.add_to_watchlist('AAPL'))
        self.assertTrue(self.tracker.is_in_watchlist('AAPL'))

    def test_add_nonexistent_to_watchlist(self):
        self.assertFalse(self.tracker.add_to_watchlist('NOPE'))

    def test_remove_from_watchlist(self):
        self.tracker.add_to_watchlist('AAPL')
        self.assertTrue(self.tracker.remove_from_watchlist('AAPL'))
        self.assertFalse(self.tracker.is_in_watchlist('AAPL'))

    def test_get_watchlist_with_notes(self):
        self.tracker.add_to_watchlist('AAPL', 'Watching Apple')
        wl = self.tracker.get_watchlist()
        self.assertEqual(len(wl), 1)
        self.assertEqual(wl[0]['symbol'], 'AAPL')
        self.assertEqual(wl[0]['watchlist_notes'], 'Watching Apple')

    def test_watchlist_empty(self):
        self.assertEqual(self.tracker.get_watchlist(), [])


class TestPriceOperations(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
            self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock')

    def tearDown(self):
        os.unlink(self.db_path)

    def test_save_price(self):
        self.tracker._save_price('AAPL', 155.50)
        assets = self.tracker.get_all_assets()
        self.assertAlmostEqual(assets[0]['current_price'], 155.50)

    def test_manual_price_update_valid(self):
        self.assertTrue(self.tracker.update_asset_values_manually('AAPL', 200.0))
        assets = self.tracker.get_all_assets()
        self.assertAlmostEqual(assets[0]['current_price'], 200.0)

    def test_manual_price_update_invalid(self):
        self.assertFalse(self.tracker.update_asset_values_manually('AAPL', -10))
        self.assertFalse(self.tracker.update_asset_values_manually('AAPL', 0))

    def test_price_history_recorded(self):
        self.tracker._save_price('AAPL', 150.0)
        self.tracker._save_price('AAPL', 155.0)
        history = self.tracker.get_price_history('AAPL')
        self.assertEqual(len(history), 2)

    def test_cleanup_old_price_history(self):
        conn = self.tracker._get_connection()
        cur = conn.cursor()
        old_date = (datetime.datetime.now() - datetime.timedelta(days=400)).isoformat()
        cur.execute("INSERT INTO price_history (asset_symbol, price, date) VALUES (?, ?, ?)",
                    ('AAPL', 100.0, old_date))
        cur.execute("INSERT INTO price_history (asset_symbol, price, date) VALUES (?, ?, ?)",
                    ('AAPL', 150.0, datetime.datetime.now().isoformat()))
        conn.commit()
        conn.close()
        self.tracker._cleanup_price_history()
        history = self.tracker.get_price_history('AAPL')
        self.assertEqual(len(history), 1)
        self.assertAlmostEqual(history[0]['price'], 150.0)

    @patch.object(InvestmentTracker, '_fetch_stock_price', return_value=175.0)
    def test_update_single_asset_stock(self, mock_fetch):
        result = InvestmentTracker.update_single_asset_price(self.tracker, 'AAPL', 'stock')
        self.assertTrue(result)
        mock_fetch.assert_called_once_with('AAPL')

    @patch.object(InvestmentTracker, '_fetch_crypto_price', return_value=50000.0)
    def test_update_single_asset_crypto(self, mock_fetch):
        with patch.object(InvestmentTracker, 'update_single_asset_price', return_value=True):
            self.tracker.add_asset('BTC', 'Bitcoin', 'crypto')
        result = InvestmentTracker.update_single_asset_price(self.tracker, 'BTC', 'crypto')
        self.assertTrue(result)
        mock_fetch.assert_called_once_with('BTC')


class TestCurrencyConversion(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    def test_eur_passthrough(self):
        self.assertAlmostEqual(self.tracker._convert_to_eur(100.0, 'EUR'), 100.0)
        self.assertAlmostEqual(self.tracker._convert_to_eur(100.0, None), 100.0)

    def test_zero_or_negative(self):
        self.assertIsNone(self.tracker._convert_to_eur(0.0, 'USD'))
        self.assertIsNone(self.tracker._convert_to_eur(-5.0, 'USD'))

    @patch.object(InvestmentTracker, '_get_exchange_rate', return_value=1.2)
    def test_pence_converted_to_pounds(self, mock_rate):
        # London quotes come in GBp (pence): 500p = 5 GBP = 6 EUR at 1.2
        self.assertAlmostEqual(self.tracker._convert_to_eur(500.0, 'GBp'), 6.0)
        mock_rate.assert_called_once_with('GBP')

    @patch.object(InvestmentTracker, '_get_exchange_rate', return_value=None)
    def test_unknown_currency_gives_no_price(self, mock_rate):
        self.assertIsNone(self.tracker._convert_to_eur(100.0, 'XYZ'))

    @patch.object(InvestmentTracker, '_get_exchange_rate', return_value=0.92)
    def test_conversion_with_rate(self, mock_rate):
        self.assertAlmostEqual(self.tracker._convert_to_eur(100.0, 'USD'), 92.0)


class TestCryptoSymbols(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    @patch.object(InvestmentTracker, '_fetch_with_backoff')
    def test_fetches_from_api(self, mock_fetch):
        mock_response = MagicMock()
        mock_response.json.return_value = [
            {'symbol': 'btc', 'id': 'bitcoin'},
            {'symbol': 'xyz', 'id': 'some-coin'},
        ]
        mock_fetch.return_value = mock_response
        backend._crypto_cache.update(map=None, timestamp=None)
        result = self.tracker.get_available_crypto_symbols()
        self.assertIn('BTC', result)
        self.assertEqual(result['BTC'], 'bitcoin')  # priority mapping
        self.assertIn('XYZ', result)

    def test_uses_cache(self):
        backend._crypto_cache.update(map={'BTC': 'bitcoin'}, timestamp=time.time())
        try:
            # A fresh tracker (as created per web request) must reuse the shared cache
            other = InvestmentTracker(self.db_path)
            self.assertEqual(other.get_available_crypto_symbols(), {'BTC': 'bitcoin'})
        finally:
            backend._crypto_cache.update(map=None, timestamp=None)

    @patch.object(InvestmentTracker, '_fetch_with_backoff', return_value=None)
    def test_fallback_on_api_failure(self, mock_fetch):
        backend._crypto_cache.update(map=None, timestamp=None)
        result = self.tracker.get_available_crypto_symbols()
        self.assertIn('BTC', result)
        self.assertEqual(result['BTC'], 'bitcoin')


class TestFetchWithBackoff(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    @patch('backend.requests.get')
    def test_success_first_try(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_get.return_value = mock_resp
        result = self.tracker._fetch_with_backoff('http://example.com', max_retries=3, initial_delay=0.01)
        self.assertEqual(result, mock_resp)
        self.assertEqual(mock_get.call_count, 1)

    @patch('backend.time.sleep')
    @patch('backend.requests.get')
    def test_retries_on_429(self, mock_get, mock_sleep):
        rate_limited = MagicMock(status_code=429)
        success = MagicMock(status_code=200)
        mock_get.side_effect = [rate_limited, success]
        result = self.tracker._fetch_with_backoff('http://example.com', max_retries=3, initial_delay=0.01)
        self.assertEqual(result, success)
        self.assertEqual(mock_get.call_count, 2)

    @patch('backend.requests.get')
    def test_returns_none_on_server_error(self, mock_get):
        mock_get.return_value = MagicMock(status_code=500)
        result = self.tracker._fetch_with_backoff('http://example.com', max_retries=1, initial_delay=0.01)
        self.assertIsNone(result)


class TestSearch(unittest.TestCase):
    def setUp(self):
        self.tracker, self.db_path = _make_tracker()

    def tearDown(self):
        os.unlink(self.db_path)

    def test_popular_assets(self):
        popular = self.tracker.get_popular_assets()
        self.assertGreater(len(popular), 0)
        symbols = [a['symbol'] for a in popular]
        self.assertIn('AAPL', symbols)
        self.assertIn('BTC', symbols)

    @patch.object(InvestmentTracker, 'get_available_crypto_symbols',
                  return_value={'BTC': 'bitcoin', 'ETH': 'ethereum'})
    def test_search_crypto(self, mock_crypto):
        results = self.tracker.search_available_assets('BTC', 'crypto')
        self.assertTrue(any(r['symbol'] == 'BTC' for r in results))



class TestDataIntegrityRegressions(unittest.TestCase):
    """Regression tests for bugs that silently lost or hid data."""

    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        self.tracker.add_asset('AAPL', 'Apple', 'stock', fetch_price=False)

    def tearDown(self):
        os.unlink(self.db_path)

    def test_readding_asset_keeps_transactions_and_watchlist(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 100.0)
        self.tracker.add_to_watchlist('AAPL', 'note')
        self.tracker.update_asset_values_manually('AAPL', 120.0)
        self.assertTrue(self.tracker.add_asset('AAPL', 'Apple Inc.', 'stock', fetch_price=False))
        self.assertEqual(len(self.tracker.get_transactions('AAPL')), 1)
        self.assertTrue(self.tracker.is_in_watchlist('AAPL'))
        asset = self.tracker.get_asset('AAPL')
        self.assertEqual(asset['name'], 'Apple Inc.')
        self.assertAlmostEqual(asset['current_price'], 120.0)

    def test_dividends_and_fees_count_in_pnl(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 100.0, fees=5.0, transaction_date='2024-01-02')
        _insert_dividend(self.db_path, 'AAPL', '2024-05-10', 2.0)            # 20 gross, 27.5 % tax -> 14.5
        self.tracker.add_transaction('AAPL', 'fee', 1, 3.0)                   # -3
        self.tracker.update_asset_values_manually('AAPL', 110.0)
        row = self.tracker.get_portfolio_summary()[0]
        self.assertAlmostEqual(row['total_invested'], 1005.0)
        self.assertAlmostEqual(row['dividends'], 14.5)
        self.assertAlmostEqual(row['other_fees'], 3.0)
        self.assertAlmostEqual(row['profit_loss'], 1100.0 + 14.5 - 3.0 - 1005.0)

    def test_cannot_delete_buy_needed_by_sell(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 100.0)
        self.tracker.add_transaction('AAPL', 'sell', 5, 110.0)
        buy = [t for t in self.tracker.get_transactions() if t['transaction_type'] == 'buy'][0]
        self.assertFalse(self.tracker.delete_transaction(buy['id']))
        self.assertIn('sells', self.tracker.last_error)
        self.assertEqual(len(self.tracker.get_transactions()), 2)

    def test_delete_missing_transaction_and_asset_fail(self):
        self.assertFalse(self.tracker.delete_transaction(9999))
        self.assertIn('not found', self.tracker.last_error)
        self.assertFalse(self.tracker.delete_asset('NOPE'))
        self.assertIn('not found', self.tracker.last_error)

    def test_manual_price_for_missing_asset_fails(self):
        self.assertFalse(self.tracker.update_asset_values_manually('NOPE', 10.0))
        self.assertIn('not found', self.tracker.last_error)

    def test_error_message_recorded(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'sell', 1, 100.0))
        self.assertIn('only 0 held', self.tracker.last_error)

    def test_invalid_and_future_dates_rejected(self):
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 1, 1.0, transaction_date='20.12.2026'))
        future = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
        self.assertFalse(self.tracker.add_transaction('AAPL', 'buy', 1, 1.0, transaction_date=future))
        self.assertTrue(self.tracker.add_transaction('AAPL', 'buy', 1, 1.0, transaction_date='2024-01-15'))

    def test_commodity_and_index_symbols_allowed(self):
        self.assertTrue(self.tracker.add_asset('GC=F', 'Gold', 'commodity', fetch_price=False))
        self.assertEqual(self.tracker._validate_symbol('^gspc'), '^GSPC')

    def test_fully_sold_position_leaves_portfolio(self):
        self.tracker.add_transaction('AAPL', 'buy', 0.3, 100.0)
        self.tracker.add_transaction('AAPL', 'buy', 0.3, 100.0)
        self.tracker.add_transaction('AAPL', 'sell', 0.6, 100.0)
        self.assertEqual(self.tracker.get_portfolio_summary(), [])



def _insert_dividend(db_path, symbol, ex_date, per_share, currency='EUR', fx=1.0):
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO dividend_events VALUES (?, ?, ?, ?, ?)", (symbol, ex_date, per_share, currency, fx))
    conn.commit()
    conn.close()


class TestDividends(unittest.TestCase):
    """Automatic dividends: holdings on the ex-date x payout, EUR conversion, tax."""

    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        backend._fx_history_cache.clear()
        self.tracker.add_asset('AAPL', 'Apple', 'stock', fetch_price=False)

    def tearDown(self):
        backend._fx_history_cache.clear()
        os.unlink(self.db_path)

    def test_holdings_on_ex_date(self):
        t = self.tracker
        t.add_transaction('AAPL', 'buy', 10, 100.0, transaction_date='2024-01-10')
        t.add_transaction('AAPL', 'buy', 5, 100.0, transaction_date='2024-03-01')   # on the ex-date: not entitled
        t.add_transaction('AAPL', 'sell', 15, 100.0, transaction_date='2024-06-01')
        for d in ('2023-12-01', '2024-03-01', '2024-04-01', '2024-07-01'):
            _insert_dividend(self.db_path, 'AAPL', d, 1.0)
        got = {p['ex_date']: p['shares'] for p in t.get_dividend_payouts()}
        self.assertEqual(got, {'2024-03-01': 10, '2024-04-01': 15})

    def test_tax_rate_applied_and_changeable(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 100.0, transaction_date='2024-01-10')
        _insert_dividend(self.db_path, 'AAPL', '2024-02-01', 1.0, 'USD', 0.9)
        p = self.tracker.get_dividend_payouts()[0]
        self.assertEqual((p['gross_eur'], p['tax_eur'], p['net_eur']), (9.0, 2.48, 6.52))   # 27.5 % KESt
        self.assertTrue(self.tracker.update_settings({'dividend_tax_rate': 0}))
        self.assertEqual(self.tracker.get_dividend_payouts()[0]['net_eur'], 9.0)

    def test_settings_validation(self):
        self.assertEqual(self.tracker.get_settings()['dividend_tax_rate'], 27.5)
        self.assertFalse(self.tracker.update_settings({'dividend_tax_rate': 120}))
        self.assertFalse(self.tracker.update_settings({'dividend_tax_rate': 'abc'}))
        self.assertFalse(self.tracker.update_settings({'colour': 'red'}))
        self.assertEqual(self.tracker.get_settings()['dividend_tax_rate'], 27.5)

    def test_income_includes_closed_positions(self):
        self.tracker.add_transaction('AAPL', 'buy', 10, 100.0, transaction_date='2024-01-10')
        self.tracker.add_transaction('AAPL', 'sell', 10, 100.0, transaction_date='2024-06-01')
        _insert_dividend(self.db_path, 'AAPL', '2024-02-01', 1.0)
        self.assertEqual(self.tracker.get_portfolio_summary(), [])
        income = self.tracker.get_income_summary()
        self.assertEqual(income['dividends_gross'], 10.0)
        self.assertEqual(income['by_year'], {'2024': 7.25})

    @staticmethod
    def _ticker(divs, currency):
        import pandas as pd
        ticker = MagicMock()
        ticker.dividends = pd.Series(list(divs.values()),
                                     index=pd.DatetimeIndex(list(divs.keys())).tz_localize('Europe/London'))
        ticker.fast_info = {'currency': currency}
        return ticker

    @staticmethod
    def _fx(closes):
        import pandas as pd
        fx = MagicMock()
        fx.history.return_value = pd.DataFrame({'Close': list(closes.values())},
                                               index=pd.DatetimeIndex(list(closes.keys())))
        return fx

    @patch('backend.yf.Ticker')
    def test_sync_converts_pence_with_ex_date_rate(self, mock_ticker):
        self.tracker.add_asset('VOD.L', 'Vodafone', 'stock', fetch_price=False)
        self.tracker.add_transaction('VOD.L', 'buy', 100, 1.0, transaction_date='2024-01-02')
        tickers = {
            'VOD.L': self._ticker({'2024-06-06': 4.5, '2024-11-21': 2.0}, 'GBp'),
            'EURGBP=X': self._fx({'2024-06-05': 0.85, '2024-11-20': 0.90}),   # GBP per EUR
        }
        mock_ticker.side_effect = lambda sym: tickers[sym]
        self.assertTrue(self.tracker.sync_dividends('VOD.L'))
        payouts = {p['ex_date']: p['gross_eur'] for p in self.tracker.get_dividend_payouts('VOD.L')}
        # 100 x 4.5 pence = 4.50 GBP / 0.85 = 5.29 EUR; 2.00 GBP / 0.90 = 2.22 EUR
        self.assertEqual(payouts, {'2024-06-06': 5.29, '2024-11-21': 2.22})
        self.assertIsNotNone(self.tracker.get_asset('VOD.L')['dividends_synced_at'])

    @patch('backend.yf.Ticker')
    def test_sync_skips_crypto_and_accumulating(self, mock_ticker):
        import pandas as pd
        self.tracker.add_asset('BTC', 'Bitcoin', 'crypto', fetch_price=False)
        self.assertTrue(self.tracker.sync_dividends('BTC'))
        mock_ticker.assert_not_called()
        acc = MagicMock()
        acc.dividends = pd.Series(dtype=float)
        mock_ticker.return_value = acc
        self.assertTrue(self.tracker.sync_dividends('AAPL'))
        self.assertEqual(self.tracker.get_dividend_payouts(), [])

    @patch.object(InvestmentTracker, 'sync_dividends', return_value=True)
    def test_sync_all_only_stale_assets_with_trades(self, mock_sync):
        self.tracker.add_asset('MSFT', 'Microsoft', 'stock', fetch_price=False)   # no trades: skipped
        self.tracker.add_transaction('AAPL', 'buy', 1, 1.0)
        self.tracker.sync_all_dividends()
        mock_sync.assert_called_once_with('AAPL')
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE assets SET dividends_synced_at = CURRENT_TIMESTAMP")
        conn.commit(); conn.close()
        mock_sync.reset_mock()
        self.tracker.sync_all_dividends()
        mock_sync.assert_not_called()

    def test_migration_deletes_manual_dividends_once(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO transactions (asset_symbol, transaction_type, amount, price_per_unit, total_value) "
                     "VALUES ('AAPL', 'dividend', 10, 1, 10)")
        conn.execute("PRAGMA user_version = 0")
        conn.commit(); conn.close()
        InvestmentTracker(self.db_path)
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], backend.SCHEMA_VERSION)
        # Already migrated: a later open runs nothing again
        conn.execute("INSERT INTO transactions (asset_symbol, transaction_type, amount, price_per_unit, total_value) "
                     "VALUES ('AAPL', 'buy', 1, 1, 1)")
        conn.commit(); conn.close()
        InvestmentTracker(self.db_path)
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)
        conn.close()

    def test_delete_asset_removes_its_dividends(self):
        self.tracker.add_transaction('AAPL', 'buy', 1, 1.0, transaction_date='2024-01-02')
        _insert_dividend(self.db_path, 'AAPL', '2024-02-01', 1.0)
        self.assertTrue(self.tracker.delete_asset('AAPL'))
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM dividend_events").fetchone()[0], 0)
        conn.close()


class TestMarketHistory(unittest.TestCase):
    """Chart history: Yahoo / CoinGecko / local fallback, EUR conversion, caching."""

    def setUp(self):
        self.tracker, self.db_path = _make_tracker()
        backend._history_cache.clear()
        self.tracker.add_asset('VOD.L', 'Vodafone', 'stock', fetch_price=False)
        self.tracker.add_asset('BTC', 'Bitcoin', 'crypto', fetch_price=False)
        self.tracker.add_asset('MANUAL', 'Manual', 'stock', fetch_price=False)

    def tearDown(self):
        backend._history_cache.clear()
        os.unlink(self.db_path)

    @staticmethod
    def _yahoo(closes, currency):
        import pandas as pd
        idx = pd.date_range('2026-01-01', periods=len(closes), freq='D', tz='Europe/London')
        ticker = MagicMock()
        ticker.history.return_value = pd.DataFrame({'Close': closes}, index=idx)
        ticker.fast_info = {'currency': currency}
        return ticker

    @patch.object(InvestmentTracker, '_get_exchange_rate', return_value=1.2)
    @patch('backend.yf.Ticker')
    def test_stock_history_converted_from_pence(self, mock_ticker, mock_rate):
        mock_ticker.return_value = self._yahoo([100.0, 110.0, 120.0], 'GBp')
        h = self.tracker.get_market_history('VOD.L', '1y')
        self.assertEqual(h['source'], 'yahoo')
        self.assertEqual([round(p[1], 4) for p in h['points']], [1.2, 1.32, 1.44])
        mock_ticker.return_value.history.assert_called_with(period='1y', interval='1d')

    @patch('backend.yf.Ticker')
    def test_history_is_cached(self, mock_ticker):
        mock_ticker.return_value = self._yahoo([1.0, 2.0], 'EUR')
        self.tracker.get_market_history('VOD.L', '1m')
        self.tracker.get_market_history('VOD.L', '1m')
        self.assertEqual(mock_ticker.return_value.history.call_count, 1)

    @patch('backend.yf.Ticker')
    def test_crypto_uses_yahoo_eur_pair_first(self, mock_ticker):
        mock_ticker.return_value = self._yahoo([40000.0, 41000.0], 'EUR')
        h = self.tracker.get_market_history('BTC', '1d')
        self.assertEqual(h['source'], 'yahoo')
        mock_ticker.assert_called_with('BTC-EUR')

    @patch.object(InvestmentTracker, '_coingecko_get')
    @patch('backend.yf.Ticker')
    def test_crypto_falls_back_to_coingecko(self, mock_ticker, mock_cg):
        mock_ticker.return_value = self._yahoo([], 'EUR')
        resp = MagicMock()
        resp.json.return_value = {'prices': [[1000, 1.0], [2000, 2.0], [3000, 3.0]]}
        mock_cg.return_value = resp
        with patch.object(InvestmentTracker, 'get_available_crypto_symbols', return_value={'BTC': 'bitcoin'}):
            h = self.tracker.get_market_history('BTC', '1w')
        self.assertEqual(h['source'], 'coingecko')
        self.assertEqual(h['points'], [[1000, 1.0], [2000, 2.0], [3000, 3.0]])
        self.assertIn('days=7', mock_cg.call_args[0][0])

    @patch('backend.yf.Ticker')
    def test_falls_back_to_recorded_prices(self, mock_ticker):
        mock_ticker.return_value = self._yahoo([], 'EUR')
        self.tracker.update_asset_values_manually('MANUAL', 10.0)
        self.tracker.update_asset_values_manually('MANUAL', 12.0)
        h = self.tracker.get_market_history('MANUAL', '1w')
        self.assertEqual(h['source'], 'local')
        self.assertEqual([p[1] for p in h['points']], [10.0, 12.0])

    def test_invalid_range_and_unknown_asset(self):
        self.assertIsNone(self.tracker.get_market_history('VOD.L', '5y'))
        self.assertIn('Range', self.tracker.last_error)
        self.assertIsNone(self.tracker.get_market_history('NOPE', '1y'))
        self.assertIn('not found', self.tracker.last_error)

    def test_downsample_keeps_last_point(self):
        pts = [[i, float(i)] for i in range(1000)]
        out = InvestmentTracker._downsample(pts, 400)
        self.assertEqual(len(out), 400)
        self.assertEqual(out[-1], [999, 999.0])


if __name__ == '__main__':
    unittest.main()
