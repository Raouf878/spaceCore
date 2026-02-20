"""
Check Users in Database
========================

Quick script to check which users table exists and what users are in it.
"""

import sys
sys.path.insert(0, '.')

from app.database.database import supabase


def check_users():
    """Check users in both possible tables."""
    print("\n[*] Checking for users in database...\n")

    # Check lowercase "users" table
    print("[*] Checking 'users' table (lowercase):")
    try:
        result = supabase.table("users").select("id, email").limit(10).execute()
        if result.data:
            print(f"[+] Found {len(result.data)} user(s) in 'users' table:")
            for user in result.data:
                print(f"    - {user.get('email', 'N/A')} (ID: {user['id']})")
        else:
            print("[!] 'users' table is empty")
    except Exception as e:
        print(f"[-] Error querying 'users' table: {e}")

    print()

    # Check uppercase "Users" table
    print("[*] Checking 'Users' table (uppercase):")
    try:
        result = supabase.table("Users").select("id, email, first_name, last_name").limit(10).execute()
        if result.data:
            print(f"[+] Found {len(result.data)} user(s) in 'Users' table:")
            for user in result.data:
                print(f"    - {user.get('email', 'N/A')} (ID: {user['id']})")
        else:
            print("[!] 'Users' table is empty")
    except Exception as e:
        print(f"[-] Error querying 'Users' table: {e}")

    print()

    # Check for old test farms
    print("[*] Checking for old TEST farms:")
    try:
        result = supabase.table("farm_boundaries").select("id, farm_name, user_id").like('farm_name', 'TEST_%').execute()
        if result.data:
            print(f"[!] Found {len(result.data)} old TEST farm(s):")
            for farm in result.data[:5]:  # Show first 5
                print(f"    - {farm['farm_name']} (user_id: {farm['user_id']})")
            print("\n[!] Run 'python app/database/clear_test_data.py' to remove old test data")
        else:
            print("[+] No old TEST farms found")
    except Exception as e:
        print(f"[-] Error checking farms: {e}")

    print()


if __name__ == "__main__":
    check_users()
