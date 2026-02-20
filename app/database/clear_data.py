"""
Database Cleanup Script
=======================

Clears all data from the database tables in the correct order
to respect foreign key constraints.

Usage:
    python app/database/clear_data.py
"""

import asyncio
import sys

sys.path.insert(0, '.')

from app.database.database import supabase


async def clear_database():
    """Clear all data from database tables."""
    print("\n🗑️  Starting database cleanup...\n")

    # Order matters: delete from child tables first to avoid FK constraint violations
    tables_to_clear = [
        "processing_errors",
        "vegetation_indices",
        "job_executions",
        "farm_boundaries",
        "farms",
        "Users",  # Capital U for Supabase Auth table
    ]

    for table in tables_to_clear:
        try:
            # Delete all records from the table
            # Note: Supabase doesn't have a truncate method, so we delete with a condition that's always true
            result = supabase.table(table).delete().neq('id', '00000000-0000-0000-0000-000000000000').execute()
            print(f"✅ Cleared table: {table}")
        except Exception as e:
            print(f"⚠️  Error clearing {table}: {e}")

    print("\n✅ Database cleanup completed!\n")


if __name__ == "__main__":
    asyncio.run(clear_database())
