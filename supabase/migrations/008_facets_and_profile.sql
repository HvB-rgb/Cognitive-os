-- ============================================================
-- Deferred classification: objective facets + user profile
-- Migration: 008_facets_and_profile.sql
-- ============================================================
--
-- WHY THIS EXISTS
--
-- A single `bucket` used to be chosen at ingest time and written once,
-- destructively. That works only if a piece of content means the same thing to
-- everyone — and it doesn't. A cooking video is professional learning for a
-- chef and downtime for a lawyer. The old prompt resolved this with universal
-- rules ("celebrity chef clips → ALWAYS Entertainment"), which encoded one
-- worldview for every user.
--
-- The fix is to stop committing at write time. Two kinds of data:
--
--   facets   — objective, user-independent. What the content IS: topics,
--              entities, form, depth. Identical for every user.
--   profile  — who the reader is: current job, what they're becoming, what
--              they're learning, what they follow for fun.
--
-- The subjective question (is this learning or leisure for THIS person?) is
-- then derived at read time by profile.derive_role() from those two, so the
-- same stored row resolves differently per user and editing a profile
-- re-sorts history with no re-classification pass.
--
-- SCOPE NOTE
--
-- Embedding storage is deliberately NOT here. It was removed alongside
-- services/embeddings.py pending a rebuild, and the column's dimension is
-- fixed by whichever model gets chosen (384 for bge-small, 768 for
-- nomic-embed-text, 1024 for mxbai-embed-large). Committing to a dimension
-- before choosing the model would mean dropping and recreating the column
-- later. It goes in migration 009 once that decision is made.
--
-- SAFETY
--
-- Both columns are nullable with no default and no backfill. Existing rows are
-- untouched, and the ingest path writes bucket/cognitive_mode exactly as
-- before. Applying this changes nothing user-visible on its own.

-- 1. Objective facets, stored as JSONB rather than typed columns.
--    JSONB because the facet schema will keep changing — topics and entities
--    are arrays of unknown length, and typed columns would mean a migration
--    every time a facet is added. Shape is documented in
--    backend/services/facets.py, where FACET_SCHEMA_VERSION tracks changes.
ALTER TABLE cognitive_entries ADD COLUMN IF NOT EXISTS facets JSONB NULL;

-- 2. User profile — the input side of read-time role derivation.
--    Without it there is no way to tell the chef from the lawyer, and the
--    whole model collapses back to guessing. JSONB for the same reason as
--    facets. Expected keys (all optional, see backend/services/profile.py):
--      profession            text    — free text, e.g. "corporate lawyer"
--      professional_domains  text[]  — topics that are WORK for this user
--      aspiration            text    — free text, e.g. "restaurant owner"
--      aspiration_domains    text[]  — topics they're moving toward
--      learning_goals        text[]  — what they're actively trying to learn
--      interests             text[]  — topics followed for enjoyment only
ALTER TABLE users ADD COLUMN IF NOT EXISTS profile JSONB NULL;

-- 3. GIN index on facets so read-time views can filter by topic
--    (e.g. "entries whose topics overlap my professional_domains") without a
--    sequential scan over every row.
CREATE INDEX IF NOT EXISTS cognitive_entries_facets_gin
    ON cognitive_entries
    USING gin (facets);

-- 4. Partial index for the backfill worker, which repeatedly asks "which rows
--    still need facets?". Without it that's a full scan on every batch. This
--    indexes only the un-faceted rows, so it shrinks toward empty as the
--    backfill progresses.
CREATE INDEX IF NOT EXISTS cognitive_entries_pending_facets
    ON cognitive_entries (user_id)
    WHERE facets IS NULL;
