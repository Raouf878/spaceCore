-- Fix Foreign Key Constraints Referencing User Tables
-- ======================================================
--
-- This script drops incorrect foreign keys and creates new ones
-- pointing to the correct Users table (uppercase)

-- Fix farm_boundaries table
-- -------------------------
ALTER TABLE farm_boundaries
DROP CONSTRAINT IF EXISTS farm_boundaries_user_id_fkey;

ALTER TABLE farm_boundaries
ADD CONSTRAINT farm_boundaries_user_id_fkey
FOREIGN KEY (user_id)
REFERENCES "Users"(id)
ON DELETE CASCADE;

-- Fix farms table (if it has the same issue)
-- -------------------------------------------
ALTER TABLE farms
DROP CONSTRAINT IF EXISTS farms_user_id_fkey;

ALTER TABLE farms
ADD CONSTRAINT farms_user_id_fkey
FOREIGN KEY (user_id)
REFERENCES "Users"(id)
ON DELETE CASCADE;

-- Fix any other tables with user_id foreign keys
-- -----------------------------------------------
-- Add more tables here if needed

-- Verify all constraints
-- ----------------------
SELECT
    tc.table_name,
    tc.constraint_name,
    kcu.column_name,
    ccu.table_name AS foreign_table_name,
    ccu.column_name AS foreign_column_name
FROM information_schema.table_constraints AS tc
JOIN information_schema.key_column_usage AS kcu
  ON tc.constraint_name = kcu.constraint_name
  AND tc.table_schema = kcu.table_schema
JOIN information_schema.constraint_column_usage AS ccu
  ON ccu.constraint_name = tc.constraint_name
  AND ccu.table_schema = tc.table_schema
WHERE tc.constraint_type = 'FOREIGN KEY'
  AND kcu.column_name = 'user_id'
  AND tc.table_schema = 'public'
ORDER BY tc.table_name;
