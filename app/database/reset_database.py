"""
Reset Test Data Script
=======================

Clears existing TEST data and re-seeds the database with fresh test data.
Your production data remains untouched.

This is a convenience script that combines:
1. clear_test_data.py - Removes TEST data only
2. seed_data.py - Populates with fresh test data

Usage:
    python app/database/reset_database.py
"""

import asyncio
import sys

sys.path.insert(0, '.')

from app.database.clear_test_data import clear_test_data
from app.database.seed_data import seed_database


async def reset_database():
    """Clear TEST data and re-seed with fresh test data."""
    print("\n" + "="*60)
    print("🔄 RESET TEST DATA")
    print("="*60)
    print("This will remove TEST data and re-seed with fresh test data.")
    print("Your production data will NOT be affected.\n")

    # Step 1: Clear existing TEST data
    await clear_test_data()

    # Step 2: Seed with fresh test data
    await seed_database()

    print("\n" + "="*60)
    print("✅ TEST DATA RESET COMPLETE!")
    print("="*60)
    print("\n💡 Next steps:")
    print("   1. Run: python app/AI_AGENTS/scripts/build_knowledge_graph.py")
    print("   2. Test the diagnostic agent with seeded farms")
    print("   3. Verify stress conditions are correctly identified\n")


if __name__ == "__main__":
    asyncio.run(reset_database())
