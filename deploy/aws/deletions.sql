-- Run after reconciliation as quenya_app, on the AWS target only.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() NOT IN ('quenya_live', 'quenya_rehearsal')
        OR current_user <> 'quenya_app' THEN
        RAISE EXCEPTION 'Unexpected target';
    END IF;
END $$;
CREATE SCHEMA IF NOT EXISTS media_ops;
CREATE TABLE IF NOT EXISTS media_ops.pending_delete (path text PRIMARY KEY);
CREATE OR REPLACE FUNCTION media_ops.enqueue() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog AS $$
BEGIN
    INSERT INTO media_ops.pending_delete VALUES (OLD.image_path) ON CONFLICT DO NOTHING;
    RETURN OLD;
END $$;
CREATE OR REPLACE TRIGGER cleanup_upload AFTER DELETE ON quenya.uploads
FOR EACH ROW EXECUTE FUNCTION media_ops.enqueue();
COMMIT;
