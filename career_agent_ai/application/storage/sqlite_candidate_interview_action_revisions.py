"""Durable owner-scoped revisions for candidate interview-action pagination."""

from __future__ import annotations

from sqlite3 import Connection

_INTERVIEW_PHASES = "'interview_approval', 'interview_reconciliation'"


def initialize_candidate_interview_action_revisions(connection: Connection) -> None:
    """Install transactional revision triggers after the career-loop table exists."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS candidate_interview_action_revisions (
            candidate_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL CHECK(
                typeof(revision) = 'integer'
                AND revision BETWEEN 1 AND 9223372036854775807
            )
        )
        """
    )
    connection.execute(
        f"""
        INSERT OR IGNORE INTO candidate_interview_action_revisions(candidate_id, revision)
        SELECT DISTINCT owner_user_id, 1
        FROM autonomous_career_loops
        WHERE owner_user_id IS NOT NULL AND phase IN ({_INTERVIEW_PHASES})
        """
    )
    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_candidate_interview_action_revision_insert
        AFTER INSERT ON autonomous_career_loops
        WHEN NEW.owner_user_id IS NOT NULL AND NEW.phase IN ({_INTERVIEW_PHASES})
        BEGIN
            INSERT INTO candidate_interview_action_revisions(candidate_id, revision)
            VALUES (NEW.owner_user_id, 1)
            ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
        END
        """
    )
    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_candidate_interview_action_revision_delete
        AFTER DELETE ON autonomous_career_loops
        WHEN OLD.owner_user_id IS NOT NULL AND OLD.phase IN ({_INTERVIEW_PHASES})
        BEGIN
            INSERT INTO candidate_interview_action_revisions(candidate_id, revision)
            VALUES (OLD.owner_user_id, 1)
            ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
        END
        """
    )
    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_candidate_interview_action_revision_update
        AFTER UPDATE OF run_id, owner_user_id, phase, payload_json, version
        ON autonomous_career_loops
        WHEN (
            OLD.run_id IS NOT NEW.run_id
            OR OLD.owner_user_id IS NOT NEW.owner_user_id
            OR OLD.phase IS NOT NEW.phase
            OR OLD.payload_json IS NOT NEW.payload_json
            OR OLD.version IS NOT NEW.version
        )
        AND (OLD.phase IN ({_INTERVIEW_PHASES}) OR NEW.phase IN ({_INTERVIEW_PHASES}))
        BEGIN
            INSERT INTO candidate_interview_action_revisions(candidate_id, revision)
            SELECT OLD.owner_user_id, 1
            WHERE OLD.owner_user_id IS NOT NULL
              AND OLD.phase IN ({_INTERVIEW_PHASES})
            ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;

            INSERT INTO candidate_interview_action_revisions(candidate_id, revision)
            SELECT NEW.owner_user_id, 1
            WHERE NEW.owner_user_id IS NOT NULL
              AND NEW.phase IN ({_INTERVIEW_PHASES})
              AND (
                  NEW.owner_user_id IS NOT OLD.owner_user_id
                  OR OLD.phase IS NULL
                  OR OLD.phase NOT IN ({_INTERVIEW_PHASES})
              )
            ON CONFLICT(candidate_id) DO UPDATE SET revision = revision + 1;
        END
        """
    )
