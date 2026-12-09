
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.resources import Resource, ResourceVersion


def reject_resource_version(
    db: Session,
    *,
    resource_version_id: UUID,
) -> ResourceVersion:
    """Reject a resource version awaiting review without committing."""

    # Première lecture pour retrouver la ressource associée.
    resource_version = db.get(ResourceVersion, resource_version_id)

    if resource_version is None:
        raise ValueError("Resource version not found.")

    # Verrouillage dans le même ordre que les autres services.
    resource = db.scalar(
        select(Resource)
        .where(Resource.id == resource_version.resource_id)
        .with_for_update()
    )

    if resource is None:
        raise ValueError("Resource not found.")

    resource_version = db.scalar(
        select(ResourceVersion)
        .where(ResourceVersion.id == resource_version_id)
        .with_for_update()
    )

    if resource_version is None:
        raise ValueError("Resource version not found.")

    if resource_version.resource_id != resource.id:
        raise ValueError("Resource version association changed.")

    if resource_version.status != "needs_review":
        raise ValueError(
            "Only resource versions awaiting review can be rejected."
        )

    resource_version.status = "rejected"
    resource.status = (
    "published" if resource.current_version_id is not None else "rejected"
    )

    db.flush()

    return resource_version
