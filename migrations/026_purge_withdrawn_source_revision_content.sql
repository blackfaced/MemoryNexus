-- Historical revisions retain their identity and dependency links after withdrawal.
ALTER TABLE source_evidence_records
    DROP CONSTRAINT source_evidence_lifecycle_shape_check,
    ADD CONSTRAINT source_evidence_lifecycle_shape_check CHECK (
        (withdrawn_at IS NULL AND NOT is_tombstone AND normalized_evidence IS NOT NULL)
        OR
        (withdrawn_at IS NOT NULL AND normalized_evidence IS NULL AND (is_tombstone OR NOT is_current))
    );

-- Repair records withdrawn before this migration, without waiting for a replay.
UPDATE source_evidence_records AS history
SET normalized_evidence = NULL, withdrawn_at = tombstone.withdrawn_at
FROM source_evidence_records AS tombstone
WHERE tombstone.is_current AND tombstone.is_tombstone
  AND history.source_product = tombstone.source_product
  AND history.source_installation_id = tombstone.source_installation_id
  AND history.source_record_type = tombstone.source_record_type
  AND history.source_record_id = tombstone.source_record_id
  AND NOT history.is_current AND history.normalized_evidence IS NOT NULL;

-- Run inside the Gateway transaction, including for writers predating this migration.
CREATE FUNCTION purge_withdrawn_source_revision_content() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE source_evidence_records
    SET normalized_evidence = NULL, withdrawn_at = NEW.withdrawn_at
    WHERE source_product = NEW.source_product
      AND source_installation_id = NEW.source_installation_id
      AND source_record_type = NEW.source_record_type
      AND source_record_id = NEW.source_record_id
      AND NOT is_current AND normalized_evidence IS NOT NULL;
    RETURN NEW;
END;
$$;

CREATE TRIGGER purge_source_history_on_withdrawal
AFTER INSERT ON source_evidence_records
FOR EACH ROW WHEN (NEW.is_tombstone)
EXECUTE FUNCTION purge_withdrawn_source_revision_content();
