
"""protect immutable resource versions

Revision ID: 7374fc1add40
Revises: 4aa76b13b6dd
Create Date: 2026-12-06 22:57:49.833315
"""

from collections.abc import Sequence

from alembic import op

revision: str = "7374fc1add40"
down_revision: str | None = "4aa76b13b6dd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Protect resource version identity and lifecycle.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION protect_resource_version()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('published', 'rejected') THEN
                    RAISE EXCEPTION
                        'Published or rejected resource versions cannot be deleted.';
                END IF;

                RETURN OLD;
            END IF;

            IF OLD.status IN ('published', 'rejected') THEN
                RAISE EXCEPTION
                    'Published or rejected resource versions are immutable.';
            END IF;

            IF NEW.id IS DISTINCT FROM OLD.id
                OR NEW.resource_id IS DISTINCT FROM OLD.resource_id
                OR NEW.version_number IS DISTINCT FROM OLD.version_number
                OR NEW.created_at IS DISTINCT FROM OLD.created_at
                OR NEW.created_by_type IS DISTINCT FROM OLD.created_by_type
            THEN
                RAISE EXCEPTION
                    'Resource version identity fields cannot be modified.';
            END IF;

            IF OLD.status = 'draft'
                AND NEW.status NOT IN ('draft', 'needs_review')
            THEN
                RAISE EXCEPTION
                    'Invalid resource version transition from draft.';
            END IF;

            IF OLD.status = 'needs_review'
                AND NEW.status NOT IN (
                    'needs_review',
                    'published',
                    'rejected'
                )
            THEN
                RAISE EXCEPTION
                    'Invalid resource version transition from needs_review.';
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_protect_resource_version
        BEFORE UPDATE OR DELETE ON resource_versions
        FOR EACH ROW
        EXECUTE FUNCTION protect_resource_version();
        """
    )

    # Protect content and source associations belonging to terminal versions.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION protect_resource_version_content()
        RETURNS TRIGGER AS $$
        DECLARE
            old_version_id UUID;
            new_version_id UUID;
            version_status VARCHAR(20);
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                old_version_id :=
                    (to_jsonb(OLD) ->> TG_ARGV[0])::UUID;
            END IF;

            IF TG_OP <> 'DELETE' THEN
                new_version_id :=
                    (to_jsonb(NEW) ->> TG_ARGV[0])::UUID;
            END IF;

            IF old_version_id IS NOT NULL THEN
                SELECT status
                INTO version_status
                FROM resource_versions
                WHERE id = old_version_id;

                IF version_status IN ('published', 'rejected') THEN
                    RAISE EXCEPTION
                        'Content of published or rejected resource versions is immutable.';
                END IF;
            END IF;

            IF new_version_id IS NOT NULL
                AND new_version_id IS DISTINCT FROM old_version_id
            THEN
                SELECT status
                INTO version_status
                FROM resource_versions
                WHERE id = new_version_id;

                IF version_status IN ('published', 'rejected') THEN
                    RAISE EXCEPTION
                        'Content cannot be associated with a published or rejected resource version.';
                END IF;
            END IF;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    protected_tables = (
        ("revision_sheet_versions", "resource_version_id"),
        ("exercise_set_versions", "resource_version_id"),
        ("exercises", "exercise_set_version_id"),
        ("resource_version_subsection_versions", "resource_version_id"),
    )

    for table_name, version_column in protected_tables:
        op.execute(
            f"""
            CREATE TRIGGER trg_protect_{table_name}_content
            BEFORE INSERT OR UPDATE OR DELETE ON {table_name}
            FOR EACH ROW
            EXECUTE FUNCTION protect_resource_version_content(
                '{version_column}'
            );
            """
        )


def downgrade() -> None:
    protected_tables = (
        "revision_sheet_versions",
        "exercise_set_versions",
        "exercises",
        "resource_version_subsection_versions",
    )

    for table_name in protected_tables:
        op.execute(
            f"""
            DROP TRIGGER IF EXISTS
            trg_protect_{table_name}_content
            ON {table_name};
            """
        )

    op.execute(
        """
        DROP FUNCTION IF EXISTS protect_resource_version_content();
        """
    )

    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_protect_resource_version
        ON resource_versions;
        """
    )

    op.execute(
        """
        DROP FUNCTION IF EXISTS protect_resource_version();
        """
    )
