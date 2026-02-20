# Fix: Foreign Key Constraint Violation

## Problem Summary

The database seeder was failing with this error:
```
❌ Error creating farm boundaries: {'message': 'insert or update on table "farm_boundaries"
violates foreign key constraint "farm_boundaries_user_id_fkey"', 'code': '23503', ...}
```

## Root Cause

Your database has a **schema mismatch**:
- The actual Users table is named `Users` (with uppercase U)
- The foreign key constraint on `farm_boundaries.user_id` is pointing to `users` (lowercase)
- This mismatch causes the foreign key validation to fail

## Solution: Fix the Foreign Key Constraint

### Step 1: Run the SQL Fix Script

1. Open your **Supabase Dashboard**
2. Navigate to **SQL Editor**
3. Copy the contents of `app/database/fix_foreign_key.sql`
4. Paste and execute the script

This will:
- Drop the incorrect foreign key constraints
- Create new constraints pointing to the correct `Users` table (uppercase)
- Verify the changes

### Step 2: Verify the Fix

After running the SQL script, you should see output showing:
```
table_name       | constraint_name              | column_name | foreign_table_name
-----------------+------------------------------+-------------+-------------------
farm_boundaries  | farm_boundaries_user_id_fkey | user_id     | Users
farms            | farms_user_id_fkey           | user_id     | Users
```

### Step 3: Run the Seeder

Now you can run the seeder successfully:

```bash
python app/database/seed_data.py
```

Or for a clean start:

```bash
python app/database/reset_database.py
```

## What the Seeder Now Does

After the fix, the seeder will:
1. Query existing users from the `Users` table
2. Use those user IDs for the test farms (instead of creating new users)
3. Create 7 test farms with various stress conditions
4. All test data is prefixed with `TEST_` for easy identification

## Current Users in Database

Your database currently has these test users:
- test.jonas@farmtech.lt (ID: 00000000-0000-0000-0000-000000000001)
- test.marija@agritech.lt (ID: 00000000-0000-0000-0000-000000000002)
- test.petras@grain.lt (ID: 00000000-0000-0000-0000-000000000003)

These users will be used for the test farms once the foreign key is fixed.

## Alternative Solution

If you don't want to use these test users, you can:

1. Delete them from the Users table
2. Create real users via your application or Supabase Auth
3. Run the seeder, which will use the real users instead

## Checking Your Setup

Use this script to verify your database state:

```bash
python app/database/check_users.py
```

This will show:
- Which users exist in your database
- What their IDs are
- If there are any old test farms that need cleanup

## Need Help?

If you encounter issues:
1. Make sure the SQL script ran without errors
2. Check that users exist in the Users table
3. Verify the foreign key constraints are correct using `check_all_foreign_keys.sql`
