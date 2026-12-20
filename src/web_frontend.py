"""
Modern Web Frontend for Investment Portfolio Tracker
Flask-based web application with a clean, responsive HTML/CSS/JS interface
"""

import os
import re
import sys
import glob
import logging
import webbrowser
from threading import Timer, Lock
from flask import Flask, render_template, jsonify, request, g

# Import our backend as the top-level module `backend` (same module object that
# demo.py and the tests use, so patches and caches are shared).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backend import InvestmentTracker  # noqa: E402

logger = logging.getLogger(__name__)

app = Flask(__name__,
            template_folder=os.path.join(os.path.dirname(__file__), '..', 'templates'),
            static_folder=os.path.join(os.path.dirname(__file__), '..', 'static'))
# No CORS: the UI is served from this same origin. Allowing all origins would let
# any website open in the browser read and change the portfolio via this local API.

# Project root directory for database discovery
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Thread-safe database name management
_db_lock = Lock()
_current_db_name = "my_assets.db"

# Regex for safe database names: alphanumeric, underscores, hyphens, dots only
DB_NAME_PATTERN = re.compile(r'^[A-Za-z0-9_\-]+\.db$')


def _get_current_db_name() -> str:
    """Thread-safe getter for current database name."""
    with _db_lock:
        return _current_db_name


def _set_current_db_name(name: str):
    """Thread-safe setter for current database name."""
    global _current_db_name
    with _db_lock:
        _current_db_name = name


def _validate_db_name(db_name: str) -> str:
    """Validate and sanitize database name to prevent path traversal."""
    if not db_name:
        raise ValueError("Database name is required")

    # Strip path components — only allow bare filenames or data/filename
    # Normalize and check for traversal
    db_name = db_name.replace('\\', '/')

    # Allow 'data/name.db' or 'name.db' patterns only
    parts = db_name.split('/')
    if len(parts) > 2:
        raise ValueError("Invalid database path")
    if len(parts) == 2 and parts[0] != 'data':
        raise ValueError("Invalid database path")

    basename = parts[-1]
    if not DB_NAME_PATTERN.match(basename):
        raise ValueError("Database name may only contain letters, digits, underscores, hyphens, and must end with .db")

    if '..' in db_name:
        raise ValueError("Invalid database path")

    # Verify the resolved path is within PROJECT_ROOT
    full_path = os.path.realpath(os.path.join(PROJECT_ROOT, db_name))
    if not full_path.startswith(os.path.realpath(PROJECT_ROOT)):
        raise ValueError("Database path is outside project directory")

    return db_name


def _safe_error(e: Exception) -> str:
    """Return a safe error message without leaking internals."""
    msg = str(e)
    # Don't expose file paths or SQL details
    if any(sensitive in msg.lower() for sensitive in ('traceback', 'sql', 'errno', '/home/', '/usr/')):
        return "An internal error occurred"
    # Truncate overly long messages
    if len(msg) > 200:
        return msg[:200]
    return msg


def _result(tracker: InvestmentTracker, success: bool, fail_status: int = 400, **extra):
    """Build a JSON response from a backend bool result, including the backend's error."""
    if success:
        return jsonify({'success': True, **extra})
    error = tracker.last_error or 'Operation failed'
    status = 404 if 'not found' in error.lower() else fail_status
    return jsonify({'success': False, 'error': _safe_error(Exception(error))}), status


def get_tracker() -> InvestmentTracker:
    """Get or create a request-scoped InvestmentTracker instance."""
    if 'tracker' not in g:
        db_name = _get_current_db_name()
        db_path = os.path.join(PROJECT_ROOT, db_name)
        g.tracker = InvestmentTracker(db_path)
    return g.tracker


# Disable caching for development
@app.after_request
def add_header(response):
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


# ============== Page Routes ==============

@app.route('/')
def index():
    """Main dashboard page"""
    return render_template('index.html')


# ============== API Routes ==============

@app.route('/api/portfolio', methods=['GET'])
def get_portfolio():
    """Get portfolio summary"""
    try:
        portfolio = get_tracker().get_portfolio_summary()
        return jsonify({'success': True, 'data': portfolio})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/watchlist', methods=['GET'])
def get_watchlist():
    """Get watchlist"""
    try:
        watchlist = get_tracker().get_watchlist()
        return jsonify({'success': True, 'data': watchlist})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/watchlist', methods=['POST'])
def add_to_watchlist():
    """Add asset to watchlist"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        symbol = data.get('symbol')
        notes = data.get('notes', '')

        if not symbol:
            return jsonify({'success': False, 'error': 'Symbol is required'}), 400

        tracker = get_tracker()
        return _result(tracker, tracker.add_to_watchlist(symbol, notes))
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/watchlist/<symbol>', methods=['DELETE'])
def remove_from_watchlist(symbol):
    """Remove asset from watchlist"""
    try:
        tracker = get_tracker()
        return _result(tracker, tracker.remove_from_watchlist(symbol))
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/assets', methods=['GET'])
def get_assets():
    """Get all assets"""
    try:
        tracker = get_tracker()
        assets = tracker.get_all_assets()
        watched = {w['symbol'] for w in tracker.get_watchlist()}
        for asset in assets:
            asset['in_watchlist'] = asset['symbol'] in watched
        return jsonify({'success': True, 'data': assets})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/assets', methods=['POST'])
def add_asset():
    """Add a new asset"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        symbol = data.get('symbol')
        name = data.get('name')
        asset_type = data.get('asset_type')
        platform = data.get('platform', '')

        if not all([symbol, name, asset_type]):
            return jsonify({'success': False, 'error': 'Symbol, name, and asset_type are required'}), 400

        tracker = get_tracker()
        if not tracker.add_asset(symbol, name, asset_type, platform, fetch_price=False):
            return _result(tracker, False)
        symbol = symbol.strip().upper()
        price_updated = tracker.update_single_asset_price(symbol, asset_type)
        _sync_dividends_quietly(tracker, symbol)
        return jsonify({'success': True, 'symbol': symbol, 'price_updated': price_updated})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/assets/<symbol>', methods=['DELETE'])
def delete_asset(symbol):
    """Delete an asset"""
    try:
        tracker = get_tracker()
        return _result(tracker, tracker.delete_asset(symbol))
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/assets/<symbol>/price', methods=['PUT'])
def update_asset_price(symbol):
    """Manually update asset price"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        price = data.get('price')

        if isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0:
            return jsonify({'success': False, 'error': 'Valid positive price is required'}), 400

        tracker = get_tracker()
        return _result(tracker, tracker.update_asset_values_manually(symbol, price))
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/transactions', methods=['GET'])
def get_transactions():
    """Get all transactions"""
    try:
        symbol = request.args.get('symbol')
        transactions = get_tracker().get_transactions(symbol)
        return jsonify({'success': True, 'data': transactions})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/transactions', methods=['POST'])
def add_transaction():
    """Add a new transaction"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        asset_symbol = data.get('asset_symbol')
        transaction_type = data.get('transaction_type')
        amount = data.get('amount')
        price_per_unit = data.get('price_per_unit')
        fees = data.get('fees', 0)
        platform = data.get('platform', '')
        transaction_date = data.get('transaction_date')
        notes = data.get('notes', '')

        if not all([asset_symbol, transaction_type, amount, price_per_unit]):
            return jsonify({'success': False, 'error': 'Required fields missing'}), 400

        try:
            amount = float(amount)
            price_per_unit = float(price_per_unit)
            fees = float(fees) if fees else 0.0
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': 'Amount, price, and fees must be numbers'}), 400

        tracker = get_tracker()
        success = tracker.add_transaction(
            asset_symbol, transaction_type, amount, price_per_unit,
            fees, platform, transaction_date, notes
        )
        if success:
            asset = tracker.get_asset(asset_symbol)
            if asset and not asset.get('dividends_synced_at'):
                _sync_dividends_quietly(tracker, asset['symbol'])   # first trade of an older asset
        return _result(tracker, success)
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/transactions/<int:transaction_id>', methods=['DELETE'])
def delete_transaction(transaction_id):
    """Delete a transaction"""
    try:
        tracker = get_tracker()
        return _result(tracker, tracker.delete_transaction(transaction_id))
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/prices/refresh', methods=['POST'])
def refresh_prices():
    """Refresh all asset prices"""
    try:
        results = get_tracker().update_asset_prices()
        success_count = sum(1 for s in results.values() if s)
        return jsonify({
            'success': True,
            'updated': success_count,
            'total': len(results),
            'details': results
        })
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/prices/refresh/<symbol>', methods=['POST'])
def refresh_single_price(symbol):
    """Refresh price for a single asset"""
    try:
        tracker = get_tracker()
        asset = tracker.get_asset(symbol)

        if not asset:
            return jsonify({'success': False, 'error': 'Asset not found'}), 404

        if tracker.update_single_asset_price(asset['symbol'], asset['asset_type']):
            return jsonify({'success': True, 'price': tracker.get_asset(asset['symbol'])['current_price']})
        return jsonify({'success': False,
                        'error': _safe_error(Exception(tracker.last_error or 'Price update failed'))}), 502
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


def _sync_dividends_quietly(tracker: InvestmentTracker, symbol: str):
    """Fetch dividend history; a failure must not fail the request (retried on next refresh)."""
    try:
        tracker.sync_dividends(symbol)
    except Exception as e:
        logger.warning("Dividend sync failed for %s: %s", symbol, e)
    tracker.last_error = None


@app.route('/api/dividends', methods=['GET'])
def get_dividends():
    """Calculated dividend payouts (?symbol= optional) plus income totals"""
    try:
        tracker = get_tracker()
        symbol = request.args.get('symbol')
        return jsonify({'success': True, 'data': {
            'payouts': tracker.get_dividend_payouts(symbol),
            'summary': tracker.get_income_summary(),
        }})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/settings', methods=['GET'])
def get_settings():
    try:
        return jsonify({'success': True, 'data': get_tracker().get_settings()})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/settings', methods=['PUT'])
def update_settings():
    try:
        data = request.get_json(silent=True)
        tracker = get_tracker()
        if not tracker.update_settings(data):
            return _result(tracker, False)
        return jsonify({'success': True, 'data': tracker.get_settings()})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/assets/<symbol>/history', methods=['GET'])
def get_asset_history(symbol):
    """Market price history for charts: ?range=1d|1w|1m|1y (default 1y)"""
    try:
        tracker = get_tracker()
        history = tracker.get_market_history(symbol, request.args.get('range', '1y'))
        if history is None:
            return _result(tracker, False)
        return jsonify({'success': True, 'data': history})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/search/assets', methods=['GET'])
def search_assets():
    """Search for available assets"""
    try:
        query = request.args.get('q', '')
        asset_type = request.args.get('type')

        if len(query) < 1:
            popular = get_tracker().get_popular_assets()
            return jsonify({'success': True, 'data': popular})

        results = get_tracker().search_available_assets(query, asset_type)
        return jsonify({'success': True, 'data': results})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/popular-assets', methods=['GET'])
def get_popular_assets():
    """Get popular assets for quick selection"""
    try:
        popular = get_tracker().get_popular_assets()
        return jsonify({'success': True, 'data': popular})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/price-history', methods=['GET'])
def get_price_history():
    """Get price history"""
    try:
        symbol = request.args.get('symbol')
        history = get_tracker().get_price_history(symbol)
        return jsonify({'success': True, 'data': history})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


# ============== Database Management Routes ==============

@app.route('/api/databases', methods=['GET'])
def list_databases():
    """List all available database files"""
    try:
        db_files = []
        current = _get_current_db_name()
        get_tracker()  # make sure the current database file exists so it is listed

        # Check project root
        for db_path in glob.glob(os.path.join(PROJECT_ROOT, '*.db')):
            db_name = os.path.basename(db_path)
            db_files.append({
                'name': db_name,
                'path': db_name,
                'size': os.path.getsize(db_path),
                'is_current': db_name == current
            })

        # Check data folder
        data_folder = os.path.join(PROJECT_ROOT, 'data')
        if os.path.isdir(data_folder):
            for db_path in glob.glob(os.path.join(data_folder, '*.db')):
                db_name = os.path.basename(db_path)
                relative_path = os.path.join('data', db_name)
                db_files.append({
                    'name': db_name,
                    'path': relative_path,
                    'size': os.path.getsize(db_path),
                    'is_current': relative_path == current
                })

        return jsonify({'success': True, 'data': db_files, 'current': current})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/databases/load', methods=['POST'])
def load_database():
    """Load a different database file"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        db_name = data.get('database')
        try:
            db_name = _validate_db_name(db_name)
        except ValueError as e:
            return jsonify({'success': False, 'error': str(e)}), 400

        db_path = os.path.join(PROJECT_ROOT, db_name)
        if not os.path.exists(db_path):
            return jsonify({'success': False, 'error': 'Database file not found'}), 404

        # Validate it's actually a database by trying to open it
        try:
            InvestmentTracker(db_path)
        except Exception:
            return jsonify({'success': False, 'error': 'Invalid database file'}), 400

        _set_current_db_name(db_name)

        return jsonify({'success': True, 'message': f'Successfully loaded database: {db_name}'})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


@app.route('/api/databases/create', methods=['POST'])
def create_database():
    """Create a new database file"""
    try:
        data = request.get_json(silent=True)
        if not data:
            return jsonify({'success': False, 'error': 'Request body is required'}), 400

        db_name = data.get('name')
        if not db_name:
            return jsonify({'success': False, 'error': 'Database name is required'}), 400

        # Ensure .db extension
        if not db_name.endswith('.db'):
            db_name += '.db'

        # Sanitize: use only basename
        db_name = os.path.basename(db_name)

        try:
            db_name = _validate_db_name(db_name)
        except ValueError as e:
            return jsonify({'success': False, 'error': str(e)}), 400

        db_path = os.path.join(PROJECT_ROOT, db_name)

        if os.path.exists(db_path):
            return jsonify({'success': False, 'error': 'Database already exists'}), 400

        # Create the new database
        InvestmentTracker(db_path)
        _set_current_db_name(db_name)

        return jsonify({'success': True, 'message': f'Successfully created database: {db_name}'})
    except Exception as e:
        return jsonify({'success': False, 'error': _safe_error(e)}), 500


def open_browser():
    """Open the web browser after server starts"""
    webbrowser.open('http://127.0.0.1:5000')


def main():
    """Run the Flask application"""
    print("=" * 50)
    print("Investment Portfolio Tracker")
    print("=" * 50)
    print("Starting web server...")
    print("Opening browser at http://127.0.0.1:5000")
    print("Press Ctrl+C to stop the server")
    print("=" * 50)

    # Open browser after a short delay
    Timer(1.5, open_browser).start()

    # Run Flask app
    app.run(host='127.0.0.1', port=5000, debug=False)


if __name__ == '__main__':
    main()
