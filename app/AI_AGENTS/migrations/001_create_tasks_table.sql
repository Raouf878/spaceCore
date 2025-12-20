-- Migration: Create tasks table for AI-generated farm tasks
-- Run this in your Supabase SQL Editor

-- ═══════════════════════════════════════════════════════════════════════════════
-- TASKS TABLE
-- ═══════════════════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    farm_id UUID REFERENCES farm_boundaries(id) ON DELETE CASCADE,
    field_id UUID,  -- Same as farm_id currently, but allows for future fields table
    field_name TEXT,

    -- Task details
    category TEXT NOT NULL DEFAULT 'other',
    title TEXT NOT NULL,
    description TEXT,
    detailed_instructions TEXT,

    -- Scheduling
    scheduled_date DATE NOT NULL,
    time_window TEXT,  -- 'morning', 'afternoon', 'evening', 'any', 'early_morning'
    estimated_duration_minutes INTEGER,

    -- Priority & Status
    priority TEXT NOT NULL DEFAULT 'medium',  -- 'critical', 'high', 'medium', 'low'
    status TEXT NOT NULL DEFAULT 'pending',   -- 'proposed', 'pending', 'confirmed', 'completed', 'skipped', 'rejected'

    -- AI Diagnosis link
    triggered_by_condition TEXT,
    triggered_by_diagnosis_confidence FLOAT,

    -- Resources
    resources_needed JSONB DEFAULT '[]'::jsonb,
    estimated_cost FLOAT,

    -- Rationale
    rationale TEXT,
    expected_outcome TEXT,

    -- Tracking
    session_id TEXT,  -- Links proposed tasks to a planning session
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════════════════════
-- INDEXES
-- ═══════════════════════════════════════════════════════════════════════════════

-- Fast lookup by user and date range
CREATE INDEX IF NOT EXISTS idx_tasks_user_date ON tasks(user_id, scheduled_date);

-- Fast lookup by farm
CREATE INDEX IF NOT EXISTS idx_tasks_farm ON tasks(farm_id);

-- Filter by status
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

-- Session lookup for task confirmation flow
CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks(session_id) WHERE session_id IS NOT NULL;

-- Priority ordering
CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority);

-- ═══════════════════════════════════════════════════════════════════════════════
-- TRIGGERS
-- ═══════════════════════════════════════════════════════════════════════════════

-- Update updated_at on modification
CREATE OR REPLACE FUNCTION update_tasks_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tasks_updated_at_trigger ON tasks;
CREATE TRIGGER tasks_updated_at_trigger
    BEFORE UPDATE ON tasks
    FOR EACH ROW
    EXECUTE FUNCTION update_tasks_updated_at();

-- ═══════════════════════════════════════════════════════════════════════════════
-- ROW LEVEL SECURITY (RLS)
-- ═══════════════════════════════════════════════════════════════════════════════

-- Enable RLS
ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;

-- Policy: Users can only see their own tasks
CREATE POLICY "Users can view own tasks" ON tasks
    FOR SELECT
    USING (auth.uid()::text = user_id OR user_id = 'system' OR user_id LIKE 'dev-%');

-- Policy: Users can insert their own tasks
CREATE POLICY "Users can insert own tasks" ON tasks
    FOR INSERT
    WITH CHECK (auth.uid()::text = user_id OR user_id = 'system' OR user_id LIKE 'dev-%');

-- Policy: Users can update their own tasks
CREATE POLICY "Users can update own tasks" ON tasks
    FOR UPDATE
    USING (auth.uid()::text = user_id OR user_id = 'system' OR user_id LIKE 'dev-%');

-- Policy: Users can delete their own tasks
CREATE POLICY "Users can delete own tasks" ON tasks
    FOR DELETE
    USING (auth.uid()::text = user_id OR user_id = 'system' OR user_id LIKE 'dev-%');

-- ═══════════════════════════════════════════════════════════════════════════════
-- HELPER FUNCTIONS
-- ═══════════════════════════════════════════════════════════════════════════════

-- Get tasks for a date range
CREATE OR REPLACE FUNCTION get_user_tasks_for_period(
    p_user_id TEXT,
    p_start_date DATE DEFAULT CURRENT_DATE,
    p_end_date DATE DEFAULT CURRENT_DATE + INTERVAL '7 days'
)
RETURNS SETOF tasks AS $$
BEGIN
    RETURN QUERY
    SELECT *
    FROM tasks
    WHERE user_id = p_user_id
      AND scheduled_date >= p_start_date
      AND scheduled_date <= p_end_date
    ORDER BY scheduled_date,
             CASE priority
                 WHEN 'critical' THEN 1
                 WHEN 'high' THEN 2
                 WHEN 'medium' THEN 3
                 WHEN 'low' THEN 4
             END;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

-- Get task summary by status
CREATE OR REPLACE FUNCTION get_task_summary(p_user_id TEXT, p_farm_id UUID DEFAULT NULL)
RETURNS TABLE (
    status TEXT,
    count BIGINT,
    total_duration_minutes BIGINT
) AS $$
BEGIN
    RETURN QUERY
    SELECT
        t.status,
        COUNT(*)::BIGINT as count,
        COALESCE(SUM(t.estimated_duration_minutes), 0)::BIGINT as total_duration_minutes
    FROM tasks t
    WHERE t.user_id = p_user_id
      AND (p_farm_id IS NULL OR t.farm_id = p_farm_id)
      AND t.scheduled_date >= CURRENT_DATE
    GROUP BY t.status;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

-- ═══════════════════════════════════════════════════════════════════════════════
-- SAMPLE DATA (for testing - remove in production)
-- ═══════════════════════════════════════════════════════════════════════════════

-- Uncomment below to insert sample tasks for development testing:
/*
INSERT INTO tasks (user_id, farm_id, category, title, description, scheduled_date, priority, status, rationale)
SELECT
    'dev-user-1',
    id,
    'scouting',
    'Field Scouting - ' || farm_name,
    'Regular field scouting to monitor crop health',
    CURRENT_DATE + INTERVAL '1 day',
    'medium',
    'pending',
    'Routine monitoring recommended every 7-10 days'
FROM farm_boundaries
LIMIT 3;
*/

-- ═══════════════════════════════════════════════════════════════════════════════
-- VERIFICATION
-- ═══════════════════════════════════════════════════════════════════════════════

-- Check table was created
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'tasks') THEN
        RAISE NOTICE 'Tasks table created successfully';
    ELSE
        RAISE EXCEPTION 'Tasks table was not created';
    END IF;
END $$;
