ALTER TABLE runs ADD COLUMN kind text NOT NULL DEFAULT 'standard' CHECK (kind IN ('standard','blind'));
CREATE UNIQUE INDEX runs_single_blind ON runs (dataset_id) WHERE kind='blind';
CREATE TABLE blind_seals (
    mattress_id text PRIMARY KEY,
    sealed_by uuid NOT NULL REFERENCES users(id),
    source_dataset_id uuid NOT NULL REFERENCES datasets(id),
    sealed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE reading_claims (
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    mattress_id text NOT NULL,
    user_id uuid NOT NULL REFERENCES users(id),
    claimed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset_id, mattress_id, user_id)
);
CREATE INDEX reading_claims_mattress ON reading_claims (mattress_id);
CREATE INDEX datasets_rows_gin ON datasets USING gin (rows jsonb_path_ops);
