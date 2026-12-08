-- Test-only stub for the Supabase auth schema.
-- Runs before migrations; all statements are idempotent so it is safe on a
-- real Supabase database (where the schema already exists).

CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
    id                  uuid PRIMARY KEY,
    email               text,
    raw_user_meta_data  jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$ SELECT NULLIF(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
