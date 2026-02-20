"""
Clear Test Data Only
=====================

Removes only TEST data (prefixed with TEST_) from the database,
leaving your production data intact.

Usage:
    python app/database/clear_test_data.py
"""

import asyncio
import sys

sys.path.insert(0, '.')

from app.database.database import supabase


async def clear_test_data():
    """Clear only test data from database."""
    print("\n🗑️  Clearing TEST data only...\n")
    print("⚠️  This will remove:")
    print("   - Test farms (TEST_*)")
    print("   - Associated vegetation indices")
    print("   - Associated processing errors")
    print("   - Test auth users (test.*.farmtech.lt, test.*.agritech.lt, test.*.grain.lt)\n")

    # Delete test farm boundaries (will cascade to vegetation_indices and processing_errors)
    try:
        result = supabase.table("farm_boundaries").delete().like('farm_name', 'TEST_%').execute()
        print(f"✅ Cleared test farm boundaries")
    except Exception as e:
        print(f"⚠️  Error clearing farm boundaries: {e}")

    # Delete test farms
    try:
        result = supabase.table("farms").delete().like('farm_name', 'TEST_%').execute()
        print(f"✅ Cleared test farms")
    except Exception as e:
        print(f"⚠️  Error clearing farms: {e}")

    # Delete test users from public.Users table
    test_emails = [
        "test.jonas@farmtech.lt",
        "test.marija@agritech.lt",
        "test.petras@grain.lt",
    ]

    for email in test_emails:
        try:
            # Get user ID first
            result = supabase.table("Users").select("id").eq("email", email).execute()
            if result.data and len(result.data) > 0:
                user_id = result.data[0]["id"]

                # Delete from Users table
                supabase.table("Users").delete().eq("email", email).execute()

                # Delete from auth.users using Admin API
                try:
                    supabase.auth.admin.delete_user(user_id)
                    print(f"✅ Deleted test user: {email}")
                except Exception as e:
                    print(f"⚠️  Could not delete auth user {email}: {e}")
        except Exception as e:
            print(f"⚠️  Could not find user {email}: {e}")

    print("\n✅ Test data cleanup completed!")
    print("   Your production data and users remain intact.\n")


if __name__ == "__main__":
    asyncio.run(clear_test_data())
