import uuid

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel


class GraphEntity(BaseModel):
    """
    A distinct entity (person, org, concept, ...) extracted from a collection's
    documents. Unique per (collection, normalized name) so mentions of the same
    entity across documents collapse to one node — that shared node is what
    makes graph expansion work.
    """

    __tablename__ = "graph_entities"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_collections.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(512))
    name_normalized: Mapped[str] = mapped_column(String(512), index=True)
    entity_type: Mapped[str] = mapped_column(String(64), default="concept")
    mention_count: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (
        UniqueConstraint(
            "collection_id",
            "name_normalized",
            name="uq_graph_entities_collection_name",
        ),
    )


class GraphMention(BaseModel):
    """
    Links an entity to a specific chunk (by its Qdrant point ID). Two chunks
    that both mention the same entity are graph neighbours; that co-occurrence
    is how a relational query walks from a retrieved chunk to related ones.
    """

    __tablename__ = "graph_mentions"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_collections.id", ondelete="CASCADE"), index=True
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graph_entities.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    qdrant_point_id: Mapped[uuid.UUID] = mapped_column(index=True)

    __table_args__ = (
        Index("ix_graph_mentions_entity_point", "entity_id", "qdrant_point_id"),
    )
