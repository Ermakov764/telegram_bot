from __future__ import annotations

import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FileSearchDoc, FileSemanticVector


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}", text.lower()) if t]


def index_semantic(db: Session, *, version_id, scope_id: str, body: str) -> None:
    tokens = _tokenize(body)
    if not tokens:
        return
    digest = hashlib.sha256(" ".join(sorted(set(tokens))).encode()).hexdigest()
    row = db.get(FileSemanticVector, version_id) or FileSemanticVector(version_id=version_id, scope_id=scope_id)
    row.token_digest = digest
    row.tokens_json = tokens[:500]
    db.add(row)


def semantic_search(db: Session, scope_id: str, query: str, *, limit: int = 20) -> list[dict]:
    """Token-overlap search (API mode=semantic). Not embedding-based semantic retrieval."""
    q_tokens = set(_tokenize(query))
    if not q_tokens:
        return []
    rows = db.scalars(select(FileSemanticVector).where(FileSemanticVector.scope_id == scope_id).limit(500)).all()
    scored = []
    for row in rows:
        tokens = set(row.tokens_json or [])
        if not tokens:
            continue
        overlap = len(q_tokens & tokens)
        if overlap:
            doc = db.get(FileSearchDoc, row.version_id)
            scored.append((overlap, str(row.version_id), doc.name if doc else ""))
    scored.sort(key=lambda x: -x[0])
    return [{"version_id": vid, "name": name, "score": score} for score, vid, name in scored[:limit]]