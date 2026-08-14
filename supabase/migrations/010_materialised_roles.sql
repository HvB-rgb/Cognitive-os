-- ============================================================
-- Materialised roles: the read-time derivation, made readable
-- Migration: 010_materialised_roles.sql
-- ============================================================
--
-- profile.derive_role() answers "is this learning or leisure for THIS person"
-- from facets plus persona. It has existed and been tested since migration 008
-- and nothing in the product has ever called it, because of where it lives:
--
--   derive_role()  is Python, in the backend
--   the frontend   reads Supabase DIRECTLY (lib/supabase.ts), not via the API
--
-- So the function is simply unreachable from the data path that renders pages.
-- Three ways out:
--
--   1. Port derive_role to TypeScript.
--      Two implementations of the one rule that decides what a user's corpus
--      means. They drift, and the drift is silent.
--
--   2. Route the frontend through the backend for entries.
--      A larger architectural change than this feature justifies, and it makes
--      every page render depend on a second service being up.
--
--   3. Materialise the result. <- this
--      Compute at write time and when the persona changes, store it, let the
--      frontend read it like any other column.
--
-- The cost of (3) is that "derived at read time" becomes "derived and cached".
-- Editing a persona no longer re-sorts history for free — it has to trigger a
-- recompute. That is a real weakening of the original design, but it is a
-- background job over a few hundred rows, not a redesign, and it buys a single
-- implementation of the rule in the language it was written and tested in.
--
-- role_reason is stored alongside deliberately. When a user disagrees with a
-- role, "food is one of your professional domains" is a correctable statement;
-- a bare label is an argument.

ALTER TABLE cognitive_entries ADD COLUMN IF NOT EXISTS role TEXT NULL;
ALTER TABLE cognitive_entries ADD COLUMN IF NOT EXISTS role_reason TEXT NULL;
ALTER TABLE cognitive_entries ADD COLUMN IF NOT EXISTS role_confidence REAL NULL;

-- NULL role is meaningful, not missing: derive_role() abstains when a user has
-- no persona rather than guessing, because guessing would hand the chef the
-- lawyer's answer with false confidence. The UI should read NULL as "set your
-- persona", never as "consume".
COMMENT ON COLUMN cognitive_entries.role IS
    'Derived from facets + user persona. NULL means derive_role abstained — '
    'usually no persona set. Recomputed when the persona changes.';

-- The common query is "this user's entries, filtered by role".
CREATE INDEX IF NOT EXISTS cognitive_entries_user_role
    ON cognitive_entries (user_id, role);

-- Finds rows needing a recompute after a persona change or a facet backfill.
CREATE INDEX IF NOT EXISTS cognitive_entries_pending_role
    ON cognitive_entries (user_id)
    WHERE role IS NULL;
