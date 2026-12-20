#!/usr/bin/env python3
"""
Investment Portfolio Tracker - Main Launcher
Modern web interface (HTML/CSS/JS + Flask backend)
"""

import sys
import os
import subprocess
import traceback
import signal

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(PROJECT_ROOT, 'src')
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

DEMO_DB = os.path.join('data', 'demo_portfolio.db')

# (symbol, name, type, platform, fallback EUR price if the live fetch fails)
DEMO_ASSETS = [
    ('VWCE.DE', 'Vanguard FTSE All-World UCITS ETF', 'etf', 'Trade Republic', 130.0),
    ('AAPL', 'Apple Inc.', 'stock', 'Interactive Brokers', 210.0),
    ('MSFT', 'Microsoft Corporation', 'stock', 'Interactive Brokers', 400.0),
    ('BTC', 'Bitcoin', 'crypto', 'Kraken', 80000.0),
    ('ETH', 'Ethereum', 'crypto', 'Kraken', 3000.0),
]
# (symbol, type, amount, EUR price per unit, fees, date, notes)
DEMO_TRANSACTIONS = [
    ('VWCE.DE', 'buy', 20, 105.40, 1.0, '2024-01-15', 'Monthly savings plan'),
    ('VWCE.DE', 'buy', 15, 112.80, 1.0, '2024-06-14', 'Monthly savings plan'),
    ('AAPL', 'buy', 10, 170.00, 4.90, '2024-02-01', None),
    ('MSFT', 'buy', 5, 380.00, 4.90, '2024-03-10', None),
    ('MSFT', 'sell', 2, 410.00, 4.90, '2024-11-20', 'Took some profit'),
    ('BTC', 'buy', 0.05, 42000.00, 5.00, '2024-01-20', None),
    ('ETH', 'buy', 1.5, 2200.00, 3.00, '2024-02-05', None),
    ('ETH', 'fee', 1, 2.50, 0.0, '2024-12-31', 'Custody fee'),
]

def print_banner():
    """Print application banner"""
    print("=" * 75)
    print("    Investment Portfolio Tracker")
    print("=" * 75)
    print("Features:")
    print("   - Multi-currency support (EUR, USD, GBP, CHF, JPY)")
    print("   - Real-time prices (13,000+ crypto assets)")
    print("   - Modern web interface (opens in browser)")
    print("   - Searchable asset dropdown")
    print("   - Watchlist functionality")
    print("   - Portfolio composition charts")
    print("   - Transaction management")
    print("=" * 75)


def kill_existing_servers():
    """Kill any existing Flask servers running on port 5000"""
    try:
        # Find processes using port 5000
        result = subprocess.run(
            ['lsof', '-t', '-i:5000'],
            capture_output=True, text=True, timeout=5
        )
        
        if result.stdout.strip():
            pids = result.stdout.strip().split('\n')
            for pid in pids:
                try:
                    pid_int = int(pid)
                    # Don't kill ourselves
                    if pid_int != os.getpid():
                        os.kill(pid_int, signal.SIGTERM)
                        print(f"   Killed old server process (PID: {pid})")
                except (ValueError, ProcessLookupError):
                    pass
            return True
        return False
    except FileNotFoundError:
        # lsof not available, try alternative method
        try:
            result = subprocess.run(
                ['fuser', '-k', '5000/tcp'],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                print("   Killed old server process")
                return True
        except FileNotFoundError:
            pass
        return False
    except Exception:
        return False


def test_dependencies():
    """Test core dependencies"""
    print("\nTesting Dependencies...")
    
    try:
        from backend import InvestmentTracker  # noqa: F401
        print("+ Backend module")
        
        from flask import Flask
        print("+ Flask")
        
        import requests
        import yfinance
        import pandas
        print("+ All dependencies available")
        
        return True
    except ImportError as e:
        print(f"- Missing: {e}")
        return False


def launch_web_interface():
    """Launch the web interface"""
    print("\nStarting Web Server...")
    print("=" * 75)
    
    # Kill any existing server first
    if kill_existing_servers():
        print("   (Cleaned up old server)")
    
    try:
        from web_frontend import main
        main()
    except Exception as e:
        print(f"Error: {e}")
        traceback.print_exc()
        return False
    
    return True

def run_test_suite():
    """Run the test suite"""
    print("\nRunning Tests...")
    print("-" * 50)
    
    try:
        test_runner = os.path.join(PROJECT_ROOT, 'tests', 'run_all_tests.py')
        if not os.path.exists(test_runner):
            print("Test runner not found")
            return False
        
        result = subprocess.run([sys.executable, test_runner], 
                              capture_output=True, text=True, timeout=300)
        
        print(result.stdout)
        if result.stderr:
            print("Warnings/Errors:")
            print(result.stderr)
        
        return result.returncode == 0
        
    except subprocess.TimeoutExpired:
        print("Test suite timed out")
        return False
    except Exception as e:
        print(f"Test suite failed: {e}")
        return False


def create_demo_portfolio():
    """Create data/demo_portfolio.db with sample assets and transactions.
    Select it afterwards in the web UI's database dropdown (bottom of the sidebar).
    """
    from backend import InvestmentTracker

    db_path = os.path.join(PROJECT_ROOT, DEMO_DB)
    print(f"\nCreating demo portfolio in {DEMO_DB} ...")
    if os.path.exists(db_path):
        answer = input("   Demo database exists. Recreate it? [y/N]: ").strip().lower()
        if answer != 'y':
            print("   Kept existing demo database.")
            return True
        os.remove(db_path)

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    tracker = InvestmentTracker(db_path)

    for symbol, name, asset_type, platform, fallback_price in DEMO_ASSETS:
        tracker.add_asset(symbol, name, asset_type, platform, fetch_price=False)
        if tracker.update_single_asset_price(symbol, asset_type):
            print(f"   + {symbol:8} live price fetched")
        else:
            tracker.update_asset_values_manually(symbol, fallback_price)
            print(f"   + {symbol:8} offline, using sample price EUR {fallback_price:,.2f}")

    for symbol, tx_type, amount, price, fees, date, notes in DEMO_TRANSACTIONS:
        if not tracker.add_transaction(symbol, tx_type, amount, price, fees,
                                       transaction_date=date, notes=notes):
            print(f"   - Failed: {tx_type} {symbol}: {tracker.last_error}")
            return False

    tracker.add_to_watchlist('MSFT', 'Watching after partial sell')

    # Dividends are calculated automatically from Yahoo payouts (AAPL, MSFT pay; VWCE.DE accumulates)
    synced = tracker.sync_all_dividends(force=True)
    if all(synced.values()):
        print(f"   + dividends: {len(tracker.get_dividend_payouts())} payouts calculated")
    else:
        print("   - dividends: offline, they are fetched on the next price refresh")
    print(f"Demo portfolio created: {len(DEMO_ASSETS)} assets, {len(DEMO_TRANSACTIONS)} transactions.")
    print(f"Launch the web interface and pick '{os.path.basename(DEMO_DB)}' in the database dropdown.")
    return True


def main():
    """Main launcher"""
    print_banner()
    
    if not test_dependencies():
        print("\nMissing dependencies!")
        print("Run: pip install -r requirements.txt")
        return 1
    
    print("\n+ Ready!")
    
    while True:
        print("\nOptions:")
        print("   [1] Launch Web Interface")
        print("   [2] Run Tests")
        print("   [3] Create Demo Portfolio")
        print("   [0] Exit")
        
        try:
            choice = input("\nChoice (0-3): ").strip()
            
            if choice == '1':
                launch_web_interface()
            
            elif choice == '2':
                run_test_suite()
            
            elif choice == '3':
                create_demo_portfolio()
            
            elif choice == '0':
                print("\nGoodbye!")
                break
            
            else:
                print("Invalid choice.")
                
        except KeyboardInterrupt:
            print("\n\nGoodbye!")
            break
        except Exception as e:
            print(f"\nError: {e}")
    
    return 0

if __name__ == "__main__":
    sys.exit(main())
