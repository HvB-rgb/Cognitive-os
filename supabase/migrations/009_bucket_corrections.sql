-- ============================================================
-- Bucket corrections — the first real training labels
-- Migration: 009_bucket_corrections.sql
-- ============================================================
--
-- Every bucket in the database was written by a model. Nothing in the system
-- has ever recorded a human saying "that's wrong", which is why the old Naive
-- Bayes classifier scoring 96.7% against stored buckets was meaningless — it
-- was grading itself against its own output.
--
-- This table is where that changes. A correction is the one signal in the
-- system that isn't model-generated, so it's worth storing separately rather
-- than only mutating cognitive_entries.bucket and losing the fact that a
-- correction ever happened.
--
-- Two distinct uses:
--
--   Immediate — moving the entry changes what its bucket "holds", and
--   bucket_profiles is computed from entries, so the next classification
--   already sees the corrected picture. No retraining, no separate feedback
--   path. That happens whether or not this table exists.
--
--   Later — a corpus of (topics, wrong_bucket, right_bucket) is exactly the
--   labelled data a supervised model would need, and the only honest source
--   of it. Recurring corrections also point at systematic prompt failures.
--
-- topics is snapshotted rather than joined, because facets get re-extracted
-- when the vocabulary changes; the label needs to record what the content
-- looked like AT THE MOMENT the user judged it.

CREATE TABLE IF NOT EXISTS bucket_corrections (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    entry_id    UUID NOT NULL REFERENCES cognitive_entries(id) ON DELETE CASCADE,
    from_bucket TEXT,          -- NULL if the entry had no bucket
    to_bucket   TEXT NOT NULL,
    topics      JSONB,         -- snapshot of facets.topics at correction time
    source      TEXT,          -- 'telegram' | 'dashboard' | 'api'
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- The common read is "this user's recent corrections", for surfacing them to
-- the classifier or reviewing what keeps going wrong.
CREATE INDEX IF NOT EXISTS bucket_corrections_user_recent
    ON bucket_corrections (user_id, created_at DESC);

-- Finding every correction for one entry — an entry corrected repeatedly is a
-- stronger signal than one corrected once.
CREATE INDEX IF NOT EXISTS bucket_corrections_entry
    ON bucket_corrections (entry_id);
