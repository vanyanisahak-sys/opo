"""PostgreSQL full-text implementation of the ResearchEngine knowledge-store contract."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..knowledge import KnowledgeStore
from .models import KnowledgePattern


class PostgresKnowledgeStore:
    def __init__(self, session: Session, tenant_id: uuid.UUID):
        self.session = session
        self.tenant_id = tenant_id

    def add(self, record: dict[str, Any]) -> str:
        value = KnowledgeStore.validate(record)
        vector_text = " ".join(str(value[key]) for key in ("title", "mechanism", "invariant", "problem", "solution", "preconditions", "limitations", "languages"))
        existing = self.session.scalar(select(KnowledgePattern).where(
            KnowledgePattern.tenant_id == self.tenant_id,
            KnowledgePattern.pattern_id == value["pattern_id"],
        ))
        data = {
            **value,
            "search_text": vector_text,
        }
        if existing is None:
            existing = KnowledgePattern(
                tenant_id=self.tenant_id, pattern_id=value["pattern_id"],
                title=value["title"], mechanism=value["mechanism"], problem=value["problem"],
                solution=value["solution"], status=value["status"], pattern_data=data,
                search_vector=func.to_tsvector("simple", vector_text),
            )
            self.session.add(existing)
        else:
            existing.title = value["title"]
            existing.mechanism = value["mechanism"]
            existing.problem = value["problem"]
            existing.solution = value["solution"]
            existing.status = value["status"]
            existing.pattern_data = data
            existing.search_vector = func.to_tsvector("simple", vector_text)
        self.session.flush()
        return value["pattern_id"]

    def search(self, query: str, limit: int = 12, include_proposed: bool = True) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        limit = min(max(int(limit), 1), 100)
        tsquery = func.plainto_tsquery("simple", query)
        statement = select(
            KnowledgePattern.pattern_data,
            KnowledgePattern.status,
            func.ts_rank(KnowledgePattern.search_vector, tsquery).label("score"),
        ).where(
            KnowledgePattern.tenant_id == self.tenant_id,
            KnowledgePattern.status.in_(["proposed", "verified"] if include_proposed else ["verified"]),
            KnowledgePattern.search_vector.op("@@")(tsquery),
        ).order_by(func.ts_rank(KnowledgePattern.search_vector, tsquery).desc()).limit(limit)
        rows = self.session.execute(statement).all()
        results = []
        for row in rows:
            item = dict(row.pattern_data)
            item["retrieval_score"] = round(float(row.score or 0), 5)
            item["trust_level"] = "evidence-backed" if row.status == "verified" else "unverified-proposal"
            results.append(item)
        return results
