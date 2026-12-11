-- Match the former default English and Urdu labels in old exports without
-- redistributing those labels or replacing a shop's own display name.
CREATE OR REPLACE FUNCTION fm_workspace_label(label text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT CASE
        WHEN md5(lower(btrim(label))) IN ('12865b465e9702f8def2d5dc832c026f', 'adc4d72e33a445dd74d09bf030f47ba6')
            THEN 'FM Solutions'
        WHEN md5(btrim(label)) IN ('8e6a5d34484bf55198c95e5e6b937e58', '69d58d43ab4ddbc22618a596f2083f36')
            THEN 'ایف ایم سلوشنز'
        ELSE label END;
$$;

CREATE OR REPLACE FUNCTION apply_fm_workspace_name() RETURNS void LANGUAGE sql AS $$
    UPDATE event SET details = jsonb_set(details, '{record}', to_jsonb(fm_workspace_label(details->>'record')))
     WHERE details->>'record' <> fm_workspace_label(details->>'record');

    UPDATE business SET profile = profile || jsonb_strip_nulls(jsonb_build_object(
        'name', fm_workspace_label(profile->>'name'), 'urdu', fm_workspace_label(profile->>'urdu')))
     WHERE id = 'FM-001' AND (profile->>'name' <> fm_workspace_label(profile->>'name')
                            OR profile->>'urdu' <> fm_workspace_label(profile->>'urdu'));
$$;

UPDATE business SET revision = revision + 1 WHERE id = 'FM-001'
   AND (profile->>'name' <> fm_workspace_label(profile->>'name')
     OR profile->>'urdu' <> fm_workspace_label(profile->>'urdu'));
SELECT apply_fm_workspace_name();
