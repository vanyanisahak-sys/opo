"""SQLite knowledge store with provenance-aware retrieval."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

TOKEN_RE = re.compile(r"[a-zA-Z0-9_+#.-]{2,}")


class KnowledgeStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def _connection(self):
        db = self._connect()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _init(self) -> None:
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS patterns (
                pattern_id TEXT PRIMARY KEY, title TEXT NOT NULL, mechanism TEXT NOT NULL,
                invariant TEXT, problem TEXT NOT NULL, solution TEXT NOT NULL,
                preconditions TEXT NOT NULL, limitations TEXT NOT NULL, languages TEXT NOT NULL,
                evidence TEXT NOT NULL, verification TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('proposed','verified','rejected')),
                provenance TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_patterns_status ON patterns(status)")
            try:
                db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS patterns_fts USING fts5(
                    pattern_id UNINDEXED, title, mechanism, invariant, problem, solution,
                    preconditions, limitations, languages, tokenize='unicode61'
                )""")
            except sqlite3.OperationalError:
                pass

    @staticmethod
    def validate(record: dict[str, Any]) -> dict[str, Any]:
        required = ("pattern_id", "title", "mechanism", "problem", "solution")
        missing = [key for key in required if not record.get(key)]
        if missing:
            raise ValueError(f"missing required pattern fields: {', '.join(missing)}")
        status = record.get("status", "proposed")
        if status not in {"proposed", "verified", "rejected"}:
            raise ValueError("status must be proposed, verified, or rejected")
        evidence = record.get("evidence", [])
        verification = record.get("verification", [])
        for field_name, items in (("evidence", evidence), ("verification", verification),
                                  ("preconditions", record.get("preconditions", [])),
                                  ("limitations", record.get("limitations", [])),
                                  ("languages", record.get("languages", []))):
            if not isinstance(items, list) or any(not isinstance(item, (dict, str)) for item in items):
                raise ValueError(f"{field_name} must be a list of strings or objects")
        if status == "verified":
            if not evidence or not verification or any(not isinstance(item, dict) for item in evidence + verification):
                raise ValueError("verified patterns require structured evidence and verification records")
            if not any(item.get("result") in {"passed", "verified", "confirmed"} for item in verification):
                raise ValueError("verified patterns require at least one explicitly passing verification result")
        return {
            "pattern_id": str(record["pattern_id"]), "title": str(record["title"]),
            "mechanism": str(record["mechanism"]), "invariant": str(record.get("invariant", "")),
            "problem": str(record["problem"]), "solution": str(record["solution"]),
            "preconditions": record.get("preconditions", []), "limitations": record.get("limitations", []),
            "languages": record.get("languages", []), "evidence": evidence,
            "verification": verification, "status": status, "provenance": record.get("provenance", {}),
        }

    def add(self, record: dict[str, Any]) -> str:
        value = self.validate(record)
        now = time.time()
        with self._connection() as db:
            db.execute("""INSERT INTO patterns VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(pattern_id) DO UPDATE SET
                title=excluded.title, mechanism=excluded.mechanism, invariant=excluded.invariant,
                problem=excluded.problem, solution=excluded.solution, preconditions=excluded.preconditions,
                limitations=excluded.limitations, languages=excluded.languages, evidence=excluded.evidence,
                verification=excluded.verification, status=excluded.status, provenance=excluded.provenance,
                updated_at=excluded.updated_at""",
                (value["pattern_id"], value["title"], value["mechanism"], value["invariant"],
                 value["problem"], value["solution"], json.dumps(value["preconditions"]),
                 json.dumps(value["limitations"]), json.dumps(value["languages"]),
                 json.dumps(value["evidence"]), json.dumps(value["verification"]), value["status"],
                 json.dumps(value["provenance"]), now, now))
            try:
                db.execute("DELETE FROM patterns_fts WHERE pattern_id=?", (value["pattern_id"],))
                db.execute("INSERT INTO patterns_fts VALUES (?,?,?,?,?,?,?,?,?)", (
                    value["pattern_id"], value["title"], value["mechanism"], value["invariant"],
                    value["problem"], value["solution"], json.dumps(value["preconditions"]),
                    json.dumps(value["limitations"]), " ".join(value["languages"])))
            except sqlite3.OperationalError:
                pass
        return value["pattern_id"]

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        for field in ("preconditions", "limitations", "languages", "evidence", "verification", "provenance"):
            item[field] = json.loads(item[field])
        return item

    def search(self, query: str, limit: int = 12, include_proposed: bool = True) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        limit = min(max(int(limit), 1), 100)
        terms = list(dict.fromkeys(t.lower() for t in TOKEN_RE.findall(query)))
        status_clause = " AND p.status IN ('proposed','verified')" if include_proposed else " AND p.status='verified'"
        found: dict[str, tuple[float, dict[str, Any]]] = {}
        with self._connection() as db:
            if terms:
                match = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms[:20])
                try:
                    rows = db.execute("SELECT p.* FROM patterns p JOIN patterns_fts f ON f.pattern_id=p.pattern_id WHERE patterns_fts MATCH ?" + status_clause + " LIMIT ?", (match, limit * 5)).fetchall()
                    for row in rows:
                        item = self._decode(row)
                        text = " ".join(str(item[k]) for k in ("title", "mechanism", "invariant", "problem", "solution", "preconditions", "limitations", "languages")).lower()
                        overlap = sum(1 for term in terms if term in text)
                        score = overlap / max(len(terms), 1) + (0.15 if item["status"] == "verified" else 0)
                        found[item["pattern_id"]] = (score, item)
                except sqlite3.OperationalError:
                    pass
            if not found:
                rows = db.execute("SELECT * FROM patterns WHERE 1=1" + status_clause.replace("p.", "")).fetchall()
                for row in rows:
                    item = self._decode(row)
                    text = " ".join(str(item[k]) for k in ("title", "mechanism", "invariant", "problem", "solution", "preconditions", "limitations", "languages")).lower()
                    overlap = sum(1 for term in terms if term in text)
                    if overlap:
                        score = overlap / max(len(terms), 1) + (0.15 if item["status"] == "verified" else 0)
                        found[item["pattern_id"]] = (score, item)
        ranked = sorted(found.values(), key=lambda pair: (pair[0], pair[1]["updated_at"]), reverse=True)
        result = []
        for score, item in ranked[:limit]:
            item["retrieval_score"] = round(score, 4)
            item["trust_level"] = "evidence-backed" if item["status"] == "verified" else "unverified-proposal"
            result.append(item)
        return result
