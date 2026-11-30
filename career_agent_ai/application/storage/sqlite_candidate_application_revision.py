"""Per-owner revisions for stable candidate recovery pagination."""
from __future__ import annotations


def install_candidate_application_collection_revision_triggers(connection) -> None:
    """Advance owner revisions transactionally for every recovery-visible mutation."""
    # Reserve the writer before catalog reads/backfill. Concurrent request-local
    # initializers must not hold competing read locks while upgrading to trigger DDL.
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS candidate_application_collection_revisions (
            user_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL CHECK(revision >= 1)
        )
        """
    )
    tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if "job_applications" in tables:
        # Backfill existing owners before installing triggers so malformed or
        # unbound historical operation rows can conservatively invalidate cursors.
        connection.execute(
            """
            INSERT OR IGNORE INTO candidate_application_collection_revisions (user_id, revision)
            SELECT DISTINCT user_id, 1 FROM job_applications
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_revision_insert
            AFTER INSERT ON job_applications
            BEGIN
                INSERT INTO candidate_application_collection_revisions VALUES (NEW.user_id, 1)
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_revision_update
            AFTER UPDATE ON job_applications
            BEGIN
                INSERT INTO candidate_application_collection_revisions VALUES (OLD.user_id, 1)
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                INSERT INTO candidate_application_collection_revisions VALUES (NEW.user_id, 1)
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_revision_delete
            AFTER DELETE ON job_applications
            BEGIN
                INSERT INTO candidate_application_collection_revisions VALUES (OLD.user_id, 1)
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
    if "job_applications" in tables and "application_external_actions" in tables:
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_link_revision_insert
            AFTER INSERT ON application_external_actions
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications WHERE application_id = NEW.application_id
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_link_revision_update
            AFTER UPDATE ON application_external_actions
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications WHERE application_id = OLD.application_id
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications WHERE application_id = NEW.application_id
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_link_revision_delete
            AFTER DELETE ON application_external_actions
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications WHERE application_id = OLD.application_id
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
    if "job_applications" in tables and "external_action_operations" in tables:
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_operation_revision_insert
            AFTER INSERT ON external_action_operations
            WHEN NEW.action_type IN ('application.submit', 'application.withdraw')
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications
                WHERE application_id = CASE
                    WHEN json_valid(NEW.payload_json)
                     AND json_type(NEW.payload_json, '$.application_id') = 'text'
                    THEN json_extract(NEW.payload_json, '$.application_id') END
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                UPDATE candidate_application_collection_revisions SET revision = revision + 1
                WHERE NOT EXISTS (
                    SELECT 1 FROM job_applications
                    WHERE application_id = CASE
                        WHEN json_valid(NEW.payload_json)
                         AND json_type(NEW.payload_json, '$.application_id') = 'text'
                        THEN json_extract(NEW.payload_json, '$.application_id') END
                );
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_operation_revision_update
            AFTER UPDATE ON external_action_operations
            WHEN OLD.action_type IN ('application.submit', 'application.withdraw')
              OR NEW.action_type IN ('application.submit', 'application.withdraw')
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications
                WHERE OLD.action_type IN ('application.submit', 'application.withdraw')
                  AND application_id = CASE
                    WHEN json_valid(OLD.payload_json)
                     AND json_type(OLD.payload_json, '$.application_id') = 'text'
                    THEN json_extract(OLD.payload_json, '$.application_id') END
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                UPDATE candidate_application_collection_revisions SET revision = revision + 1
                WHERE OLD.action_type IN ('application.submit', 'application.withdraw')
                  AND NOT EXISTS (
                    SELECT 1 FROM job_applications
                    WHERE application_id = CASE
                        WHEN json_valid(OLD.payload_json)
                         AND json_type(OLD.payload_json, '$.application_id') = 'text'
                        THEN json_extract(OLD.payload_json, '$.application_id') END
                );
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications
                WHERE NEW.action_type IN ('application.submit', 'application.withdraw')
                  AND application_id = CASE
                    WHEN json_valid(NEW.payload_json)
                     AND json_type(NEW.payload_json, '$.application_id') = 'text'
                    THEN json_extract(NEW.payload_json, '$.application_id') END
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                UPDATE candidate_application_collection_revisions SET revision = revision + 1
                WHERE NEW.action_type IN ('application.submit', 'application.withdraw')
                  AND NOT EXISTS (
                    SELECT 1 FROM job_applications
                    WHERE application_id = CASE
                        WHEN json_valid(NEW.payload_json)
                         AND json_type(NEW.payload_json, '$.application_id') = 'text'
                        THEN json_extract(NEW.payload_json, '$.application_id') END
                );
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS candidate_application_operation_revision_delete
            AFTER DELETE ON external_action_operations
            WHEN OLD.action_type IN ('application.submit', 'application.withdraw')
            BEGIN
                INSERT INTO candidate_application_collection_revisions (user_id, revision)
                SELECT user_id, 1 FROM job_applications
                WHERE application_id = CASE
                    WHEN json_valid(OLD.payload_json)
                     AND json_type(OLD.payload_json, '$.application_id') = 'text'
                    THEN json_extract(OLD.payload_json, '$.application_id') END
                ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1;
                UPDATE candidate_application_collection_revisions SET revision = revision + 1
                WHERE NOT EXISTS (
                    SELECT 1 FROM job_applications
                    WHERE application_id = CASE
                        WHEN json_valid(OLD.payload_json)
                         AND json_type(OLD.payload_json, '$.application_id') = 'text'
                        THEN json_extract(OLD.payload_json, '$.application_id') END
                );
            END
            """
        )
