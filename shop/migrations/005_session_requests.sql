ALTER TABLE sessions ADD CONSTRAINT session_public_id_unique UNIQUE (public_id);
DELETE FROM saved_request r WHERE NOT EXISTS (SELECT 1 FROM sessions s WHERE s.public_id=r.session_id);
ALTER TABLE saved_request ADD FOREIGN KEY(session_id) REFERENCES sessions(public_id) ON DELETE CASCADE;
