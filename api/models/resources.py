from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from api.models.curriculum import Chapter, Subsection, SubsectionVersion
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    and_,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, foreign, mapped_column, relationship

from core.database import Base

resource_subsections = Table(
    "resource_subsections",
    Base.metadata,
    Column("resource_id", PG_UUID(as_uuid=True), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True),
    Column("subsection_id", PG_UUID(as_uuid=True), ForeignKey("subsections.id", ondelete="RESTRICT"), primary_key=True),
    Column("position", Integer, nullable=False, default=1, server_default="1"),
    CheckConstraint("position > 0", name="ck_resource_subsection_position_positive"),
)
resource_version_subsection_versions = Table(
    "resource_version_subsection_versions",
    Base.metadata,
    Column(
        "resource_version_id",
        PG_UUID(as_uuid=True),
        ForeignKey("resource_versions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "subsection_version_id",
        PG_UUID(as_uuid=True),
        ForeignKey("subsection_versions.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
    Column("position", Integer, nullable=False),
    UniqueConstraint(
        "resource_version_id",
        "position",
        name="uq_resource_version_subsection_position",
    ),
    CheckConstraint(
        "position > 0",
        name="ck_resource_version_subsection_position_positive",
    ),
)


class Resource(Base):
    __tablename__ = "resources"
    __table_args__ = (
        CheckConstraint("resource_type IN ('revision_sheet','exercise_set')", name="ck_resource_type"),
        CheckConstraint("scope IN ('chapter','subsections')", name="ck_resource_scope"),
        CheckConstraint("status IN ('draft','needs_review','approved','published','rejected')", name="ck_resource_status"),
        CheckConstraint("version > 0", name="ck_resource_version_positive"),
        CheckConstraint("(scope = 'chapter' AND chapter_id IS NOT NULL) OR "
        "(scope = 'subsections' AND chapter_id IS NULL)", name="ck_resource_scope_target"
        ),
        ForeignKeyConstraint(
            ["id", "current_version_id"],
            ["resource_versions.resource_id", "resource_versions.id"],
            name="fk_resources_current_version",
            use_alter=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    resource_type: Mapped[str] = mapped_column(String(30), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    chapter_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("chapters.id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    created_by_type: Mapped[str | None] = mapped_column(String(20))
    subsections: Mapped[list[Subsection]] = relationship(secondary=resource_subsections, lazy="selectin")
    chapter: Mapped[Chapter | None] = relationship()
    current_version_id: Mapped[UUID | None] = mapped_column(
    PG_UUID(as_uuid=True),
    nullable=True,
    )
    versions: Mapped[list[ResourceVersion]] = relationship(
    back_populates="resource",
    foreign_keys="ResourceVersion.resource_id",
    cascade="all, delete-orphan",
    order_by="ResourceVersion.version_number",
)

    current_version: Mapped[ResourceVersion | None] = relationship(
        foreign_keys=[current_version_id],
        primaryjoin=(
            "and_("
            "Resource.id == ResourceVersion.resource_id, "
            "Resource.current_version_id == ResourceVersion.id"
            ")"
        ),
    post_update=True,
    uselist=False,
    )
    __mapper_args__: ClassVar[dict[str, object]] = {
    "polymorphic_on": resource_type,
    "polymorphic_abstract": True,
    }


class ResourceVersion(Base):
    __tablename__ = "resource_versions"
    __table_args__ = (
        UniqueConstraint(
            "resource_id",
            "version_number",
            name="uq_resource_version_number",
        ),
        UniqueConstraint(
            "resource_id",
            "id",
            name="uq_resource_version_resource_id_id",
        ),
        CheckConstraint(
            "version_number > 0",
            name="ck_resource_version_number_positive",
        ),
        CheckConstraint(
            "status IN ('draft','needs_review','published','rejected')",
            name="ck_resource_version_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    resource_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="draft",
        server_default="draft",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    created_by_type: Mapped[str | None] = mapped_column(
        String(20),
    )

    resource: Mapped[Resource] = relationship(
        back_populates="versions",
        foreign_keys=[resource_id],
    )
    subsection_versions: Mapped[list[SubsectionVersion]] = relationship(
    secondary=resource_version_subsection_versions,
    order_by=resource_version_subsection_versions.c.position,
    lazy="selectin",
    passive_deletes=True,
    )
    exercise_set_version: Mapped[ExerciseSetVersion | None] = relationship(
    back_populates="resource_version",
    cascade="all, delete-orphan",
    uselist=False,
    )
    revision_sheet_version: Mapped[RevisionSheetVersion | None] = relationship(
    back_populates="resource_version",
    cascade="all, delete-orphan",
    uselist=False,
    )


class RevisionSheetVersion(Base):
    __tablename__ = "revision_sheet_versions"

    resource_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resource_versions.id", ondelete="CASCADE"),
        primary_key=True,
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    content: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    schema_version: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="1.0",
        server_default="1.0",
    )

    resource_version: Mapped[ResourceVersion] = relationship(
        back_populates="revision_sheet_version",
    )


class ExerciseSetVersion(Base):
    __tablename__ = "exercise_set_versions"

    __table_args__ = (
        ForeignKeyConstraint(
            ["resource_id", "resource_version_id"],
            ["resource_versions.resource_id", "resource_versions.id"],
            name="fk_exercise_set_version_resource",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "resource_id",
            "resource_version_id",
            name="uq_exercise_set_version_resource",
        ),
    )

    resource_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )

    resource_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    instructions: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    grade_level: Mapped[str] = mapped_column(
    String(30),
    nullable=False,
)

    subject: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    schema_version: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="1.0",
        server_default="1.0",
    )

    resource_version: Mapped[ResourceVersion] = relationship(
        back_populates="exercise_set_version",
    )
    exercises: Mapped[list[Exercise]] = relationship(
    back_populates="exercise_set_version",
    primaryjoin=lambda: and_(
        ExerciseSetVersion.resource_id == Exercise.exercise_set_id,
        ExerciseSetVersion.resource_version_id
        == foreign(Exercise.exercise_set_version_id),
        ),
    cascade="all, delete-orphan",
    order_by="Exercise.position",
   )


class RevisionSheet(Resource):
    __tablename__ = "revision_sheets"

    resource_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    __mapper_args__ = {"polymorphic_identity": "revision_sheet"}  # noqa: RUF012


class ExerciseSet(Resource):
    __tablename__ = "exercise_sets"

    resource_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    exercises: Mapped[list[Exercise]] = relationship(back_populates="exercise_set", cascade="all, delete-orphan", order_by="Exercise.position")
    __mapper_args__ = {"polymorphic_identity": "exercise_set"}  # noqa: RUF012



class Exercise(Base):
    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint(
            "position > 0",
            name="ck_exercise_position_positive",
        ),
        CheckConstraint(
            "points > 0",
            name="ck_exercise_points_positive",
        ),
        UniqueConstraint(
            "exercise_set_version_id",
            "position",
            name="uq_exercise_set_version_position",
        ),
        CheckConstraint(
            "reasoning_type IN ('memorization','comprehension','application',"
            "'reasoning','interpretation')",
            name="ck_exercise_reasoning_type",
        ),
        UniqueConstraint(
            "id",
            "exercise_set_version_id",
            name="uq_exercise_id_version",
        ),
        ForeignKeyConstraint(
            ["exercise_set_id", "exercise_set_version_id"],
            [
                "exercise_set_versions.resource_id",
                "exercise_set_versions.resource_version_id",
            ],
            name="fk_exercise_set_version",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    exercise_set_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("exercise_sets.resource_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    position: Mapped[int] = mapped_column(Integer, nullable=False)
    exercise_type: Mapped[str] = mapped_column(String(40), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    expected_answer: Mapped[str] = mapped_column(Text, nullable=False)

    accepted_answers: Mapped[list | None] = mapped_column(JSONB)
    choices: Mapped[list[str] | None] = mapped_column(JSONB)

    source_evidence: Mapped[list[dict]] = mapped_column(
        JSONB,
        nullable=False,
    )

    evaluation_criteria: Mapped[list[dict] | None] = mapped_column(JSONB)

    reasoning_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    correction: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    points: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    exercise_set: Mapped[ExerciseSet] = relationship(
        back_populates="exercises",
    )

    exercise_set_version_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
        index=True,
    )

    exercise_set_version: Mapped[ExerciseSetVersion | None] = relationship(
    back_populates="exercises",
    primaryjoin=lambda: and_(
        Exercise.exercise_set_id == ExerciseSetVersion.resource_id,
        foreign(Exercise.exercise_set_version_id)
        == ExerciseSetVersion.resource_version_id,
        ),
    )
