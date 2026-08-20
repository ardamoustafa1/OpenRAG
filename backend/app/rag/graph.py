"""Lightweight GraphRAG — entity co-occurrence over Postgres (no Neo4j).

At ingestion, a cheap LOCAL model extracts the salient named entities from
each chunk. Entities are deduplicated per collection, and every (entity,
chunk) pair is stored as a mention. Two chunks that mention the same entity
are graph neighbours.

At query time, for relational "why/how/compare" questions, we take the top
retrieved chunks, look up the entities they mention, and pull in neighbour
chunks that share those entities — surfacing related passages that pure
vector/BM25 similarity would miss (e.g. a policy chunk and the decision chunk
that references the same project name).

Design choices:
  * Pure Postgres — no extra infrastructure to run on-prem.
  * Entity extraction is best-effort per chunk; a failure just yields no edges
    for that chunk, never a failed ingestion.
  * Neighbour ranking is by number of shared entities (co-occurrence weight).
"""

import json
import re
import unicodedata
import uuid
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.llm.client import llm_client
from app.models.graph import GraphEntity, GraphMention

logger = structlog.get_logger()

_EXTRACT_PROMPT = (
    "Extract the salient named entities (people, organizations, products, "
    "projects, places, laws/policies, key domain concepts) from the text "
    "below. Return a compact JSON array of objects with keys 'name' and "
    "'type'. Use at most 8 entities. Return ONLY the JSON array.\n\n"
    "Text:\n{text}"
)


def normalize_entity(name: str) -> str:
    """Case/diacritic-insensitive key so 'İstanbul' == 'istanbul' == 'Istanbul' == 'acik kaynak'."""
    text = name.strip().replace("ı", "i").replace("İ", "I")
    folded = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in folded if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


class GraphService:
    def __init__(self) -> None:
        self.model = settings.RAG_GRAPH_MODEL

    async def extract_and_store(
        self,
        db: Any,
        chunks: list[dict[str, Any]],
        tenant_id: str,
        collection_id: str,
        document_id: str,
    ) -> None:
        """Extract entities per chunk and persist entities + mentions."""
        if not settings.RAG_GRAPH_ENABLED or not chunks:
            return

        # entity_key -> (display_name, type)
        entities_seen: dict[str, tuple[str, str]] = {}
        # list of (entity_key, qdrant_point_id)
        mention_pairs: list[tuple[str, str]] = []

        for chunk in chunks:
            point_id = chunk.get("qdrant_point_id")
            if not point_id:
                continue
            extracted = await self._extract_entities(chunk.get("text", ""), tenant_id)
            for ent in extracted:
                key = normalize_entity(ent["name"])
                if not key:
                    continue
                entities_seen.setdefault(key, (ent["name"], ent.get("type", "concept")))
                mention_pairs.append((key, point_id))

        if not entities_seen:
            return

        try:
            await self._persist(
                db, entities_seen, mention_pairs, tenant_id, collection_id, document_id
            )
            logger.info(
                "Knowledge graph updated",
                document_id=document_id,
                entities=len(entities_seen),
                mentions=len(mention_pairs),
            )
        except Exception as e:
            # Graph is an enhancement — never fail ingestion over it
            logger.warning("Graph persistence failed", error=str(e))
            await db.rollback()

    async def _persist(
        self,
        db: Any,
        entities_seen: dict[str, tuple[str, str]],
        mention_pairs: list[tuple[str, str]],
        tenant_id: str,
        collection_id: str,
        document_id: str,
    ) -> None:
        # Upsert entities (idempotent on (collection_id, name_normalized)) and
        # resolve each key to its row id.
        key_to_id: dict[str, uuid.UUID] = {}
        for key, (display, etype) in entities_seen.items():
            stmt = (
                pg_insert(GraphEntity)
                .values(
                    tenant_id=tenant_id,
                    collection_id=collection_id,
                    name=display,
                    name_normalized=key,
                    entity_type=etype,
                )
                .on_conflict_do_update(
                    constraint="uq_graph_entities_collection_name",
                    set_={"mention_count": GraphEntity.mention_count + 1},
                )
                .returning(GraphEntity.id)
            )
            result = await db.execute(stmt)
            key_to_id[key] = result.scalar_one()

        # Insert mentions
        for key, point_id in mention_pairs:
            entity_id = key_to_id.get(key)
            if entity_id is None:
                continue
            db.add(
                GraphMention(
                    tenant_id=tenant_id,
                    collection_id=collection_id,
                    entity_id=entity_id,
                    document_id=document_id,
                    qdrant_point_id=point_id,
                )
            )
        await db.commit()

    async def _extract_entities(
        self, text: str, tenant_id: str
    ) -> list[dict[str, str]]:
        if not text.strip():
            return []
        try:
            response = await llm_client.achat(
                model=self.model,
                messages=[
                    {"role": "user", "content": _EXTRACT_PROMPT.format(text=text)}
                ],
                tenant_id=tenant_id,
                temperature=0.0,
                max_tokens=256,
            )
            content = response.choices[0].message.content or ""
            return self._parse_entities(content)
        except Exception as e:
            logger.warning("Entity extraction failed for chunk", error=str(e))
            return []

    @staticmethod
    def _parse_entities(content: str) -> list[dict[str, str]]:
        """Parse a JSON entity array, tolerating code fences / surrounding prose."""
        match = re.search(r"\[.*\]", content, re.DOTALL)
        if not match:
            return []
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
        entities = []
        for item in data:
            if isinstance(item, dict) and item.get("name"):
                entities.append(
                    {
                        "name": str(item["name"]),
                        "type": str(item.get("type", "concept")),
                    }
                )
            elif isinstance(item, str) and item.strip():
                entities.append({"name": item, "type": "concept"})
        return entities

    async def neighbor_point_ids(
        self,
        db: Any,
        collection_id: str,
        seed_point_ids: list[str],
        limit: int,
    ) -> list[str]:
        """
        Given the top retrieved chunks (seeds), return neighbour chunk point
        IDs that share entities with them, ranked by number of shared entities
        (co-occurrence strength), excluding the seeds themselves.
        """
        if not settings.RAG_GRAPH_ENABLED or not seed_point_ids:
            return []
        try:
            seed_uuids = [uuid.UUID(pid) for pid in seed_point_ids]
        except (ValueError, AttributeError):
            return []

        # Entities mentioned by the seed chunks
        entity_stmt = select(GraphMention.entity_id.distinct()).where(
            GraphMention.collection_id == collection_id,
            GraphMention.qdrant_point_id.in_(seed_uuids),
        )
        entity_rows = (await db.execute(entity_stmt)).scalars().all()
        if not entity_rows:
            return []

        # Neighbour chunks mentioning those entities, ranked by shared-entity count
        shared_count = func.count(GraphMention.entity_id.distinct()).label("shared")
        neighbor_stmt = (
            select(GraphMention.qdrant_point_id, shared_count)
            .where(
                GraphMention.collection_id == collection_id,
                GraphMention.entity_id.in_(entity_rows),
                GraphMention.qdrant_point_id.notin_(seed_uuids),
            )
            .group_by(GraphMention.qdrant_point_id)
            .order_by(shared_count.desc())
            .limit(limit)
        )
        rows = (await db.execute(neighbor_stmt)).all()
        return [str(row[0]) for row in rows]


graph_service = GraphService()
