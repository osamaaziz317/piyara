CREATE TABLE business (
    id text PRIMARY KEY CHECK (id='FM-001'), profile jsonb NOT NULL, settings jsonb NOT NULL,
    sequences jsonb NOT NULL, next_id bigint NOT NULL, owner_id text,
    revision bigint NOT NULL DEFAULT 1, remembered text NOT NULL DEFAULT '',
    imported text NOT NULL, imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE staff (id text PRIMARY KEY, username text NOT NULL, details jsonb NOT NULL, password_hash text);
CREATE UNIQUE INDEX staff_username ON staff(lower(username));
CREATE TABLE sessions (token_hash text PRIMARY KEY, public_id uuid NOT NULL, staff_id text NOT NULL REFERENCES staff,
    signed_in timestamptz NOT NULL DEFAULT now(), active_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE master (kind text NOT NULL, id text NOT NULL, code text NOT NULL, position bigint GENERATED ALWAYS AS IDENTITY,
    details jsonb NOT NULL, PRIMARY KEY(kind,id));
CREATE UNIQUE INDEX master_code ON master(kind,lower(code));
CREATE TABLE document (id text PRIMARY KEY, kind text NOT NULL, number text NOT NULL, day date NOT NULL,
    sequence bigint NOT NULL UNIQUE, status text NOT NULL CHECK(status IN ('posted','cancelled')),
    source jsonb NOT NULL, posted jsonb NOT NULL DEFAULT '{}', search_text text NOT NULL DEFAULT '');
CREATE UNIQUE INDEX document_number ON document(lower(number));
CREATE INDEX document_history ON document(kind,sequence DESC);
CREATE INDEX document_order ON document(day,sequence);
CREATE TABLE document_line (document_id text REFERENCES document ON DELETE CASCADE, position integer NOT NULL,
    details jsonb NOT NULL, PRIMARY KEY(document_id,position));
CREATE TABLE journal (document_id text REFERENCES document ON DELETE CASCADE, account text NOT NULL, day date,
    debit numeric NOT NULL, credit numeric NOT NULL, details jsonb NOT NULL DEFAULT '[]');
CREATE INDEX journal_account ON journal(account,day);
CREATE INDEX journal_document ON journal(document_id);
CREATE TABLE movement (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, document_id text REFERENCES document ON DELETE CASCADE,
    item text NOT NULL, warehouse text NOT NULL, damaged boolean NOT NULL, day date, quantity numeric NOT NULL, value numeric NOT NULL,
    lots jsonb NOT NULL);
CREATE INDEX movement_history ON movement(item,warehouse,damaged,id DESC);
CREATE INDEX movement_document ON movement(document_id);
CREATE TABLE settlement (document_id text NOT NULL REFERENCES document ON DELETE CASCADE, party text NOT NULL,
    position integer NOT NULL, details jsonb NOT NULL, PRIMARY KEY(document_id,position));
CREATE INDEX settlement_party ON settlement(party);
CREATE TABLE allocation (invoice_id text REFERENCES document ON DELETE CASCADE, source_id text REFERENCES document ON DELETE CASCADE,
    day date NOT NULL, paid numeric NOT NULL, returned numeric NOT NULL);
CREATE INDEX allocation_invoice ON allocation(invoice_id,day);
CREATE TABLE event (id text NOT NULL, kind text NOT NULL, position bigint GENERATED ALWAYS AS IDENTITY,
    details jsonb NOT NULL, PRIMARY KEY(kind,id));
CREATE TABLE saved_request (session_id uuid NOT NULL, key uuid NOT NULL, fingerprint text NOT NULL, result jsonb,
    PRIMARY KEY(session_id,key));
CREATE VIEW source_document AS
 SELECT d.*, d.source || CASE WHEN d.source ? 'lines' THEN jsonb_build_object('lines',lines.items)
    WHEN d.source ? 'voucherLines' THEN jsonb_build_object('voucherLines',lines.items) ELSE '{}'::jsonb END AS original
 FROM document d LEFT JOIN LATERAL (SELECT coalesce(jsonb_agg(details ORDER BY position),'[]') AS items
    FROM document_line WHERE document_id=d.id) lines ON true;
