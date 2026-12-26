CREATE TABLE IF NOT EXISTS portal_developers (
    username text PRIMARY KEY,
    password_hash text NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_sessions (
    token_hash text PRIMARY KEY,
    username text NOT NULL REFERENCES portal_developers (username) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_licenses (
    id uuid PRIMARY KEY,
    label text NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    version bigint NOT NULL DEFAULT 1,
    activation_hash text NOT NULL UNIQUE,
    activation_expires_at timestamptz NOT NULL,
    installation_id uuid UNIQUE,
    device_hash text UNIQUE,
    last_seen timestamptz,
    username text,
    app_state text CHECK (app_state IN ('login', 'signed_in', 'locked')),
    applied_version bigint,
    applied_enabled boolean,
    deleted_at timestamptz,
    CHECK ((installation_id IS NULL) = (device_hash IS NULL))
);

ALTER TABLE portal_licenses ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

CREATE TABLE IF NOT EXISTS portal_access_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    license_id uuid NOT NULL REFERENCES portal_licenses (id),
    developer_username text NOT NULL REFERENCES portal_developers (username),
    action text NOT NULL CHECK (action IN ('created', 'enabled', 'disabled', 'replacement', 'deleted')),
    version bigint NOT NULL,
    happened_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'portal_access_audit'::regclass
           AND conname = 'portal_access_audit_action_check'
           AND pg_get_constraintdef(oid) NOT LIKE '%''deleted''%'
    ) THEN
        ALTER TABLE portal_access_audit DROP CONSTRAINT portal_access_audit_action_check;
        ALTER TABLE portal_access_audit ADD CONSTRAINT portal_access_audit_action_check
            CHECK (action IN ('created', 'enabled', 'disabled', 'replacement', 'deleted'));
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS portal_activation_notices (
    id text PRIMARY KEY,
    session_hash text NOT NULL REFERENCES portal_sessions (token_hash) ON DELETE CASCADE,
    activation_hash text NOT NULL,
    expires_at timestamptz NOT NULL
);
