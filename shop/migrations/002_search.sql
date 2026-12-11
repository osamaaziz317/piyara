CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX document_search ON document USING gin(lower(search_text) gin_trgm_ops);
CREATE INDEX document_party_day ON document((source->>'partyId'),day,sequence);
CREATE INDEX document_reference ON document((source->>'referenceInvoiceId'));
CREATE INDEX settlement_document ON settlement(document_id);
