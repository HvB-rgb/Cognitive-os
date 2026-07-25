-- ============================================================
-- Add source_type to cognitive_entries (Reddit thread support)
-- Migration: 007_add_source_type.sql
-- ============================================================
--
-- No column previously distinguished content platform (reel vs. tweet vs.
-- article vs. Reddit thread) — only the coarser input_type ("link" /
-- "text" / "voice"). Adding a nullable source_type so new entries can be
-- tagged (e.g. 'reddit'). Nullable, no default, no backfill — existing
-- rows stay NULL; only new inserts from the app set it going forward.

ALTER TABLE cognitive_entries ADD COLUMN IF NOT EXISTS source_type TEXT NULL;
