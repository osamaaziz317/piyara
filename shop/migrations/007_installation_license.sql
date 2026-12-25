CREATE TABLE installation_license (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    installation_id uuid NOT NULL,
    token text NOT NULL CHECK (length(token) = 43),
    access text NOT NULL CHECK (access IN ('pending', 'enabled', 'disabled', 'credential_invalid')),
    revision bigint NOT NULL CHECK (revision >= 0),
    grant_text text,
    check_pending boolean NOT NULL DEFAULT false,
    CHECK ((access = 'enabled') = (grant_text IS NOT NULL)),
    CHECK (NOT check_pending OR access = 'enabled')
);
