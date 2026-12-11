-- Older books can have invoice numbers imported out of entry order.
CREATE INDEX document_kind_number ON document
    (kind, (substring(number from '-([0-9]+)$')::numeric) DESC NULLS LAST, lower(number) DESC, sequence DESC);
