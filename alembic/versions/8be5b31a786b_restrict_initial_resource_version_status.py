
"""restrict initial resource version status

Revision ID: 8be5b31a786b
Revises: 7374fc1add40
Create Date: 2026-12-09 12:31:53.552459
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8be5b31a786b"
down_revision: str | None = "7374fc1add40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION protect_resource_version()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'draft' THEN
                    RAISE EXCEPTION
                        'Resource versions must be created with draft status.';
                END IF;

                RETURN NEW;
            END IF;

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
        DROP TRIGGER IF EXISTS trg_protect_resource_version
        ON resource_versions;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_protect_resource_version
        BEFORE INSERT OR UPDATE OR DELETE ON resource_versions
        FOR EACH ROW
        EXECUTE FUNCTION protect_resource_version();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_protect_resource_version
        ON resource_versions;
        """
    )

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
