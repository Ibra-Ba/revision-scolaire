
"""enforce exercise count before publication

Revision ID: 2b990b371c92
Revises: 8be5b31a786b
Create Date: 2026-12-09 12:40:32.480758
"""

from collections.abc import Sequence

from alembic import op

revision: str = "2b990b371c92"
down_revision: str | None = "8be5b31a786b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_resource_version_publication()
        RETURNS TRIGGER AS $$
        DECLARE
            resource_kind VARCHAR(30);
            exercise_version_exists BOOLEAN;
            exercise_count INTEGER;
            min_position INTEGER;
            max_position INTEGER;
        BEGIN
            IF NEW.status <> 'published'
                OR OLD.status = 'published'
            THEN
                RETURN NEW;
            END IF;

            SELECT resource_type
            INTO resource_kind
            FROM resources
            WHERE id = NEW.resource_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Resource does not exist for resource version.';
            END IF;

            IF resource_kind = 'exercise_set' THEN

                SELECT EXISTS (
                    SELECT 1
                    FROM exercise_set_versions
                    WHERE resource_version_id = NEW.id
                )
                INTO exercise_version_exists;

                IF NOT exercise_version_exists THEN
                    RAISE EXCEPTION
                        'Exercise set version data is missing.';
                END IF;

                SELECT
                    COUNT(*),
                    MIN(position),
                    MAX(position)
                INTO
                    exercise_count,
                    min_position,
                    max_position
                FROM exercises
                WHERE exercise_set_version_id = NEW.id;

                IF exercise_count <> 10
                    OR min_position <> 1
                    OR max_position <> 10
                THEN
                    RAISE EXCEPTION
                        'An exercise set must contain exactly 10 exercises with positions 1 to 10.';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_validate_resource_version_publication
        BEFORE UPDATE OF status ON resource_versions
        FOR EACH ROW
        EXECUTE FUNCTION validate_resource_version_publication();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS
        trg_validate_resource_version_publication
        ON resource_versions;
        """
    )

    op.execute(
        """
        DROP FUNCTION IF EXISTS
        validate_resource_version_publication();
        """
    )
