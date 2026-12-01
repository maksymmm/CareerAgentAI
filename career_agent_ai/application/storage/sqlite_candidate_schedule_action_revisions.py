"""Durable owner-scoped revisions for candidate schedule-action pagination."""

from __future__ import annotations

from sqlite3 import Connection

_MAX_SQLITE_INTEGER = (1 << 63) - 1


def initialize_candidate_schedule_action_revisions(connection: Connection) -> None:
    """Install write-side revision triggers after both scheduling tables exist."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS candidate_schedule_action_revisions (
            candidate_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL CHECK(
                typeof(revision) = 'integer'
                AND revision BETWEEN 1 AND 9223372036854775807
            )
        )
        """
    )
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }

    if "scheduling_events" in tables:
        connection.execute(
            """
            INSERT OR IGNORE INTO candidate_schedule_action_revisions(candidate_id, revision)
            SELECT DISTINCT candidate_id, 1
            FROM scheduling_events
            WHERE active_action_operation_id IS NOT NULL
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_event_insert
            AFTER INSERT ON scheduling_events
            WHEN NEW.active_action_operation_id IS NOT NULL
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                VALUES (NEW.candidate_id, 1)
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_event_delete
            AFTER DELETE ON scheduling_events
            WHEN OLD.active_action_operation_id IS NOT NULL
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                VALUES (OLD.candidate_id, 1)
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_event_update
            AFTER UPDATE ON scheduling_events
            WHEN (OLD.active_action_operation_id IS NOT NULL
                  OR NEW.active_action_operation_id IS NOT NULL)
             AND (
                OLD.candidate_id IS NOT NEW.candidate_id
                OR OLD.event_id IS NOT NEW.event_id
                OR OLD.employer_name IS NOT NEW.employer_name
                OR OLD.event_type IS NOT NEW.event_type
                OR OLD.location IS NOT NEW.location
                OR OLD.start_at IS NOT NEW.start_at
                OR OLD.start_epoch_us IS NOT NEW.start_epoch_us
                OR OLD.end_at IS NOT NEW.end_at
                OR OLD.end_epoch_us IS NOT NEW.end_epoch_us
                OR OLD.timezone_name IS NOT NEW.timezone_name
                OR OLD.status IS NOT NEW.status
                OR OLD.version IS NOT NEW.version
                OR OLD.created_at IS NOT NEW.created_at
                OR OLD.updated_at IS NOT NEW.updated_at
                OR OLD.active_action_operation_id IS NOT NEW.active_action_operation_id
             )
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                VALUES (OLD.candidate_id, 1)
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;

                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                SELECT NEW.candidate_id, 1
                WHERE NEW.candidate_id <> OLD.candidate_id
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )

    if {"scheduling_events", "external_action_operations"} <= tables:
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_operation_insert
            AFTER INSERT ON external_action_operations
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                SELECT candidate_id, 1
                FROM scheduling_events
                WHERE active_action_operation_id = NEW.operation_id
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_operation_delete
            AFTER DELETE ON external_action_operations
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                SELECT candidate_id, 1
                FROM scheduling_events
                WHERE active_action_operation_id = OLD.operation_id
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_candidate_schedule_action_revision_operation_update
            AFTER UPDATE OF operation_id, action_type, status, payload_json
            ON external_action_operations
            BEGIN
                INSERT INTO candidate_schedule_action_revisions(candidate_id, revision)
                SELECT DISTINCT candidate_id, 1
                FROM scheduling_events
                WHERE active_action_operation_id IN (OLD.operation_id, NEW.operation_id)
                ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
            END
            """
        )
