CREATE TABLE entry_draft (
    staff_id text REFERENCES staff(id) ON DELETE CASCADE,
    kind text NOT NULL,
    version uuid NOT NULL,
    draft jsonb NOT NULL,
    PRIMARY KEY (staff_id, kind)
);
CREATE INDEX document_line_item ON document_line ((details->>'itemId'));
