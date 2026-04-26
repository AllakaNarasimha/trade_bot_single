#!/usr/bin/env python3
"""
Quick authentication helper for Fyers API
Generates a fresh authentication token for API access
"""

import os
import sys
from trading_api_client import AuthManagerFactory

def authenticate_fyers():
    """Authenticate with Fyers API and save token"""
    
    print("=" * 80)
    print("FYERS API AUTHENTICATION")
    print("=" * 80)
    
    # Get auth manager instance
    auth_manager = AuthManagerFactory.get_instance()
    
    # Check if already authenticated
    if auth_manager.is_authenticated:
        print("✅ Token file exists")
        
        # Try to validate the token with an actual API call
        print("🔍 Validating token with test API call...")
        from trading_api_client import PriceWatcher
        try:
            pw = PriceWatcher.get_instance()
            # Try to fetch profile or any lightweight API call to validate
            test_symbol = "NSE:SBIN-EQ"
            test_data = pw.get_historical_data(test_symbol, "1D", days_back=1)
            
            if test_data is not None and not test_data.empty:
                print("✅ Token is VALID and active!")
                print("\n" + "=" * 80)
                print("✅ AUTHENTICATION SUCCESSFUL!")
                print("=" * 80)
                print("\nYou can now run:")
                print("  python fetch_option_chain_history.py")
                print("=" * 80)
                return True
            else:
                print("⚠️  Token validation returned empty data")
                raise Exception("Token appears to be expired")
                
        except Exception as e:
            print(f"❌ Token is EXPIRED or INVALID: {e}")
            print("   Need to re-authenticate...")
            
            # Delete the old token file to force re-authentication
            import os
            token_dir = os.path.join(os.path.dirname(__file__), ".tokens")
            token_file = os.path.join(token_dir, "fyers_token.json")
            if os.path.exists(token_file):
                try:
                    os.remove(token_file)
                    print(f"   Deleted expired token: {token_file}")
                except:
                    pass
    
    print("\n📋 Authentication Steps:")
    print("   1. You'll be directed to Fyers login page")
    print("   2. Login with your Fyers credentials")
    print("   3. Authorize the application")
    print("   4. You'll be redirected (URL will contain 'auth_code')")
    print("   5. The token will be saved automatically")
    print()
    
    input("Press ENTER to open Fyers login page...")
    
    try:
        # Force re-authentication by creating a new AuthManager instance
        from trading_api_client import TradingAPIConfig
        config = TradingAPIConfig()
        config.load_from_xml()
        broker_config = config.get_all_config().get("fyers", {})
        
        # Get the auth interface and re-authenticate
        auth_interface = auth_manager.auth
        auth_result = auth_interface.authenticate(broker_config)
        
        if auth_result[0] == "success":
            print("\n" + "=" * 80)
            print("✅ AUTHENTICATION SUCCESSFUL!")
            print("=" * 80)
            print("Token saved to: .tokens/fyers_token.json")
            print("\nYou can now run:")
            print("  python fetch_option_chain_history.py")
            print("=" * 80)
            return True
        else:
            print(f"\n❌ Authentication failed: {auth_result[1]}")
            return False
            
    except Exception as e:
        print(f"\n❌ Authentication error: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    success = authenticate_fyers()
    sys.exit(0 if success else 1)
