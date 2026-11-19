"""Enterprise Analytics service for MEMORA Phase 8B.

Provides company-scoped query telemetry, aggregation, latency percentiles,
answer quality distribution, unanswered topic analysis, and query history.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, desc, func, or_
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Company, Document, DocumentChunk, QueryLog, User

logger = logging.getLogger(__name__)


def record_query_log(
    *,
    session_factory: sessionmaker[Session],
    company_id: int,
    user_id: int | None,
    query_text: str,
    result_data: dict[str, Any],
) -> str | None:
    """Record an executed RAG query into query_log safely without impacting user flow."""
    if not session_factory or not company_id or not query_text:
        return None

    try:
        diag = result_data.get("diagnostics") or {}
        timings = diag.get("timings_ms") or {}
        total_ms = float(timings.get("total_ms") or 0.0)
        retrieval_ms = float(
            timings.get("retrieval_ms")
            or timings.get("retrieval_total_ms")
            or timings.get("context_ms")
            or 0.0
        )
        verification_ms = float(timings.get("verification_ms") or 0.0)

        sources = result_data.get("sources") or []
        graph_facts = result_data.get("graph_facts") or []
        missing_aspects = result_data.get("missing_aspects") or []
        answerability = str(result_data.get("answerability") or "ANSWERABLE")
        confidence = str(result_data.get("verification_confidence") or "LOW")
        verified = bool(result_data.get("verified", False))

        is_rate_limited = bool(diag.get("rate_limited", False)) or (
            "rate limit" in str(diag.get("fallback_reason", "")).lower()
        )

        if is_rate_limited:
            status = "rate_limited"
        elif answerability == "NOT_ANSWERABLE" or not result_data.get("sufficient_evidence", True):
            status = "insufficient_evidence"
        elif verified:
            if answerability == "PARTIALLY_ANSWERABLE" or confidence == "MEDIUM":
                status = "partially_verified"
            else:
                status = "verified"
        else:
            status = "unverified"

        # Keep compact summary of cited sources (do not store full chunks or secrets)
        compact_sources = []
        for s in sources[:10]:
            compact_sources.append(
                {
                    "chunk_id": s.get("chunk_id"),
                    "title": s.get("title") or s.get("document") or "Untitled Document",
                    "score": round(float(s.get("score") or 0.0), 4),
                }
            )

        query_id = f"qry_{uuid.uuid4().hex[:16]}"
        db: Session = session_factory()
        try:
            log_entry = QueryLog(
                query_id=query_id,
                company_id=company_id,
                user_id=user_id,
                query_text=query_text[:1000].strip(),
                answer_status=status,
                answerability=answerability,
                verification_confidence=confidence,
                total_latency_ms=total_ms,
                retrieval_latency_ms=retrieval_ms,
                verification_latency_ms=verification_ms,
                num_sources=len(sources),
                num_graph_facts=len(graph_facts),
                sources_json=json.dumps(compact_sources) if compact_sources else None,
                missing_aspects_json=json.dumps(missing_aspects) if missing_aspects else None,
            )
            db.add(log_entry)
            db.commit()
            return query_id
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Failed to record QueryLog record: %s", exc)
        return None


def parse_date_range(
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
) -> tuple[datetime, datetime]:
    """Parse start and end datetimes in UTC safely, defaulting to last N days."""
    now = datetime.now(timezone.utc)
    if end_date:
        try:
            end_dt = datetime.fromisoformat(end_date)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
            if len(end_date.strip()) <= 10:  # e.g. YYYY-MM-DD
                end_dt = end_dt.replace(hour=23, minute=59, second=59)
        except Exception:
            end_dt = now
    else:
        end_dt = now

    if start_date:
        try:
            start_dt = datetime.fromisoformat(start_date)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
        except Exception:
            start_dt = end_dt - timedelta(days=days or 30)
    else:
        start_dt = end_dt - timedelta(days=days or 30)

    if start_dt > end_dt:
        start_dt, end_dt = end_dt - timedelta(days=days or 30), end_dt

    return start_dt, end_dt


def compute_percentiles(values: list[float]) -> dict[str, float]:
    """Compute min, avg, median (p50), p90, p95, max without external dependencies."""
    if not values:
        return {
            "avg": 0.0,
            "median": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "min": 0.0,
            "max": 0.0,
            "count": 0,
        }
    sorted_v = sorted(values)
    n = len(sorted_v)

    def _p(p: float) -> float:
        k = (n - 1) * (p / 100.0)
        f = int(k)
        c = min(f + 1, n - 1)
        d = k - f
        return round(sorted_v[f] * (1.0 - d) + sorted_v[c] * d, 2)

    return {
        "avg": round(sum(sorted_v) / n, 2),
        "median": _p(50),
        "p90": _p(90),
        "p95": _p(95),
        "min": round(sorted_v[0], 2),
        "max": round(sorted_v[-1], 2),
        "count": n,
    }


def get_analytics_summary(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
) -> dict[str, Any]:
    """Provide KPI summary metrics for the company within the given time window."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    base_query = db.query(QueryLog).filter(
        QueryLog.company_id == company_id,
        QueryLog.created_at >= start_dt,
        QueryLog.created_at <= end_dt,
    )

    total_queries = base_query.count()

    active_users = (
        db.query(func.count(func.distinct(QueryLog.user_id)))
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
            QueryLog.user_id.isnot(None),
        )
        .scalar()
        or 0
    )

    # Status counts
    status_rows = (
        db.query(QueryLog.answer_status, func.count(QueryLog.id))
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .group_by(QueryLog.answer_status)
        .all()
    )
    status_map = {row[0]: row[1] for row in status_rows}
    verified_count = status_map.get("verified", 0)
    partially_verified_count = status_map.get("partially_verified", 0)
    unverified_count = status_map.get("unverified", 0)
    insufficient_count = status_map.get("insufficient_evidence", 0)
    rate_limited_count = status_map.get("rate_limited", 0)

    # Verification rate = (verified + partially_verified) / total
    verified_sum = verified_count + partially_verified_count
    verification_rate = round((verified_sum / total_queries * 100), 1) if total_queries > 0 else 0.0

    # Latencies (positive values only to exclude missing telemetry)
    latencies = [
        float(r[0])
        for r in db.query(QueryLog.total_latency_ms)
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .all()
        if r[0] is not None and float(r[0]) > 0.0
    ]
    latency_stats = compute_percentiles(latencies)

    # Active documents & chunks
    active_docs = (
        db.query(func.count(Document.id))
        .filter(Document.company_id == company_id, Document.status == "indexed")
        .scalar()
        or 0
    )
    active_chunks = (
        db.query(func.count(DocumentChunk.id))
        .filter(DocumentChunk.company_id == company_id, DocumentChunk.is_active.is_(True))
        .scalar()
        or 0
    )

    kpis = {
        "total_queries": total_queries,
        "active_users": active_users,
        "verification_rate": verification_rate,
        "verification_rate_pct": verification_rate,
        "avg_latency_ms": latency_stats["avg"],
        "median_latency_ms": latency_stats["median"],
        "p95_latency_ms": latency_stats["p95"],
        "avg_total_latency_ms": latency_stats["avg"],
        "p95_total_latency_ms": latency_stats["p95"],
        "unanswered_count": insufficient_count,
        "unanswered_queries": insufficient_count,
        "active_documents": active_docs,
        "total_documents": active_docs,
        "active_chunks": active_chunks,
        "total_chunks": active_chunks,
    }

    return {
        "company_id": company_id,
        "date_range": {
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat(),
            "days": (end_dt - start_dt).days,
        },
        **kpis,
        "kpis": kpis,
        "status_breakdown": {
            "verified": verified_count,
            "partially_verified": partially_verified_count,
            "unverified": unverified_count,
            "insufficient_evidence": insufficient_count,
            "rate_limited": rate_limited_count,
        },
    }


def get_query_volume_time_series(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
) -> list[dict[str, Any]]:
    """Group queries by day to generate a continuous time series."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    # Query daily aggregates
    date_col = func.strftime("%Y-%m-%d", QueryLog.created_at)
    rows = (
        db.query(
            date_col.label("day"),
            func.count(QueryLog.id).label("total"),
            func.sum(
                case(
                    (QueryLog.answer_status.in_(["verified", "partially_verified"]), 1),
                    else_=0,
                )
            ).label("verified"),
            func.sum(
                case(
                    (QueryLog.answer_status == "unverified", 1),
                    else_=0,
                )
            ).label("unverified"),
            func.sum(
                case(
                    (QueryLog.answer_status == "insufficient_evidence", 1),
                    else_=0,
                )
            ).label("insufficient"),
            func.avg(QueryLog.total_latency_ms).label("avg_latency"),
        )
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .group_by("day")
        .order_by("day")
        .all()
    )

    day_map = {
        row.day: {
            "date": row.day,
            "total_queries": int(row.total or 0),
            "verified_queries": int(row.verified or 0),
            "unverified_queries": int(row.unverified or 0),
            "insufficient_queries": int(row.insufficient or 0),
            "avg_latency_ms": round(float(row.avg_latency or 0.0), 2),
        }
        for row in rows
    }

    # Generate complete day range without gaps
    result: list[dict[str, Any]] = []
    curr = start_dt.date()
    end_date_only = end_dt.date()
    while curr <= end_date_only:
        ds = curr.strftime("%Y-%m-%d")
        if ds in day_map:
            result.append(day_map[ds])
        else:
            result.append(
                {
                    "date": ds,
                    "total_queries": 0,
                    "verified_queries": 0,
                    "unverified_queries": 0,
                    "insufficient_queries": 0,
                    "avg_latency_ms": 0.0,
                }
            )
        curr += timedelta(days=1)

    return result


def get_answer_quality_distribution(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
) -> dict[str, Any]:
    """Provide detailed answer quality and answerability breakdown."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    total_queries = (
        db.query(func.count(QueryLog.id))
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .scalar()
        or 0
    )

    status_rows = (
        db.query(QueryLog.answer_status, func.count(QueryLog.id))
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .group_by(QueryLog.answer_status)
        .all()
    )
    status_counts = {row[0]: row[1] for row in status_rows}

    status_items = [
        {"status": "verified", "label": "Verified (High)", "color": "#27643b"},
        {"status": "partially_verified", "label": "Partially Verified", "color": "#1761a6"},
        {"status": "unverified", "label": "Unverified", "color": "#d97706"},
        {"status": "insufficient_evidence", "label": "Insufficient Evidence", "color": "#716970"},
        {"status": "rate_limited", "label": "Rate Limited", "color": "#dc2626"},
    ]
    status_distribution = []
    for item in status_items:
        cnt = status_counts.get(item["status"], 0)
        pct = round(cnt / total_queries * 100, 1) if total_queries > 0 else 0.0
        status_distribution.append(
            {
                **item,
                "count": cnt,
                "percentage": pct,
            }
        )

    # Answerability distribution (strictly accounting for all records, including unclassified/legacy)
    ans_rows = (
        db.query(QueryLog.answerability, func.count(QueryLog.id))
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .group_by(QueryLog.answerability)
        .all()
    )

    ans_counts: dict[str, int] = {
        "ANSWERABLE": 0,
        "PARTIALLY_ANSWERABLE": 0,
        "NOT_ANSWERABLE": 0,
        "UNCLASSIFIED": 0,
    }

    for raw_val, cnt in ans_rows:
        count_val = int(cnt or 0)
        if not raw_val:
            ans_counts["UNCLASSIFIED"] += count_val
        else:
            norm = str(raw_val).strip().upper()
            if norm in ("ANSWERABLE", "DIRECTLY_ANSWERABLE"):
                ans_counts["ANSWERABLE"] += count_val
            elif norm in ("PARTIALLY_ANSWERABLE", "PARTIAL", "PARTIALLY"):
                ans_counts["PARTIALLY_ANSWERABLE"] += count_val
            elif norm in ("NOT_ANSWERABLE", "UNANSWERABLE", "ABSTENTION"):
                ans_counts["NOT_ANSWERABLE"] += count_val
            else:
                ans_counts["UNCLASSIFIED"] += count_val

    answerability_distribution = [
        {
            "answerability": "ANSWERABLE",
            "key": "answerable",
            "label": "Directly Answerable",
            "count": ans_counts["ANSWERABLE"],
            "percentage": round(ans_counts["ANSWERABLE"] / total_queries * 100, 1)
            if total_queries > 0
            else 0.0,
        },
        {
            "answerability": "PARTIALLY_ANSWERABLE",
            "key": "partially_answerable",
            "label": "Partially Answerable",
            "count": ans_counts["PARTIALLY_ANSWERABLE"],
            "percentage": round(ans_counts["PARTIALLY_ANSWERABLE"] / total_queries * 100, 1)
            if total_queries > 0
            else 0.0,
        },
        {
            "answerability": "NOT_ANSWERABLE",
            "key": "unanswerable",
            "label": "Not Answerable (Abstention)",
            "count": ans_counts["NOT_ANSWERABLE"],
            "percentage": round(ans_counts["NOT_ANSWERABLE"] / total_queries * 100, 1)
            if total_queries > 0
            else 0.0,
        },
        {
            "answerability": "UNCLASSIFIED",
            "key": "unclassified",
            "label": "Unclassified",
            "count": ans_counts["UNCLASSIFIED"],
            "percentage": round(ans_counts["UNCLASSIFIED"] / total_queries * 100, 1)
            if total_queries > 0
            else 0.0,
        },
    ]

    answer_quality = {
        item["status"]: {
            "count": item["count"],
            "percentage": item["percentage"],
            "label": item["label"],
            "color": item["color"],
        }
        for item in status_distribution
    }
    ans_key_map = {
        "ANSWERABLE": "answerable",
        "PARTIALLY_ANSWERABLE": "partially_answerable",
        "NOT_ANSWERABLE": "unanswerable",
        "UNCLASSIFIED": "unclassified",
    }
    answerability = {
        ans_key_map.get(item["answerability"], item.get("key", item["answerability"].lower())): {
            "count": item["count"],
            "percentage": item["percentage"],
            "label": item["label"],
        }
        for item in answerability_distribution
    }

    return {
        "company_id": company_id,
        "total_queries": total_queries,
        "answer_quality": answer_quality,
        "answerability": answerability,
        "status_distribution": status_distribution,
        "answerability_distribution": answerability_distribution,
    }


def get_latency_metrics(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
) -> dict[str, Any]:
    """Provide average, median, and P95 latency percentiles with pipeline breakdown."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    rows = (
        db.query(
            QueryLog.total_latency_ms,
            QueryLog.retrieval_latency_ms,
            QueryLog.verification_latency_ms,
        )
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )
        .all()
    )

    totals = [float(r[0]) for r in rows if r[0] is not None and float(r[0]) > 0.0]
    retrievals = [float(r[1]) for r in rows if r[1] is not None and float(r[1]) > 0.0]
    verifications = [float(r[2]) for r in rows if r[2] is not None and float(r[2]) > 0.0]

    return {
        "company_id": company_id,
        "sample_size": len(totals),
        "total_latency": compute_percentiles(totals),
        "retrieval_latency": compute_percentiles(retrievals),
        "verification_latency": compute_percentiles(verifications),
    }


def get_unanswered_analysis(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
    limit: int = 20,
) -> dict[str, Any]:
    """Analyze queries that lacked evidence or were flagged as not answerable."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    unanswered_logs = (
        db.query(QueryLog)
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
            (
                (QueryLog.answer_status == "insufficient_evidence")
                | (QueryLog.answerability == "NOT_ANSWERABLE")
            ),
        )
        .order_by(desc(QueryLog.created_at))
        .all()
    )

    total_unanswered = len(unanswered_logs)

    # Group similar queries
    query_counts: dict[str, dict[str, Any]] = {}
    topic_counts: dict[str, int] = {}

    for log in unanswered_logs:
        q_norm = log.query_text.strip()
        if q_norm not in query_counts:
            query_counts[q_norm] = {
                "query_text": q_norm,
                "count": 0,
                "last_asked": log.created_at.isoformat() if log.created_at else None,
                "answerability": log.answerability,
                "missing_aspects": [],
            }
        query_counts[q_norm]["count"] += 1

        if log.missing_aspects_json:
            try:
                aspects = json.loads(log.missing_aspects_json)
                for a in aspects:
                    a_clean = str(a).strip()
                    if a_clean:
                        topic_counts[a_clean] = topic_counts.get(a_clean, 0) + 1
                        if a_clean not in query_counts[q_norm]["missing_aspects"]:
                            query_counts[q_norm]["missing_aspects"].append(a_clean)
            except Exception:
                pass

    sorted_queries = sorted(query_counts.values(), key=lambda x: x["count"], reverse=True)[:limit]
    sorted_topics = [
        {"topic": t, "count": c}
        for t, c in sorted(topic_counts.items(), key=lambda x: x[1], reverse=True)[:15]
    ]

    return {
        "company_id": company_id,
        "total_unanswered": total_unanswered,
        "common_unanswered_queries": sorted_queries,
        "unanswered_questions": sorted_queries,
        "top_missing_topics": sorted_topics,
        "common_missing_topics": sorted_topics,
    }


def get_top_sources(
    db: Session,
    company_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = 30,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Determine the most frequently cited knowledge sources."""
    start_dt, end_dt = parse_date_range(start_date, end_date, days)

    logs = (
        db.query(QueryLog.sources_json)
        .filter(
            QueryLog.company_id == company_id,
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
            QueryLog.sources_json.isnot(None),
        )
        .all()
    )

    total_query_samples = len(logs)
    source_stats: dict[str, dict[str, Any]] = {}

    for (s_json,) in logs:
        if not s_json:
            continue
        try:
            sources_list = json.loads(s_json)
            seen_titles = set()
            for src in sources_list:
                title = src.get("title") or "Unknown Document"
                if title not in source_stats:
                    source_stats[title] = {
                        "document_title": title,
                        "citation_count": 0,
                        "chunk_references": set(),
                    }
                if src.get("chunk_id"):
                    source_stats[title]["chunk_references"].add(src["chunk_id"])
                if title not in seen_titles:
                    seen_titles.add(title)
                    source_stats[title]["citation_count"] += 1
        except Exception:
            continue

    sorted_sources = sorted(
        source_stats.values(),
        key=lambda x: x["citation_count"],
        reverse=True,
    )[:limit]

    return [
        {
            "document_title": s["document_title"],
            "doc_title": s["document_title"],
            "citation_count": s["citation_count"],
            "distinct_chunks": len(s["chunk_references"]),
            "citation_pct": round(s["citation_count"] / total_query_samples * 100, 1)
            if total_query_samples > 0
            else 0.0,
        }
        for s in sorted_sources
    ]


def get_query_history(
    db: Session,
    company_id: int,
    *,
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
    search: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = None,
) -> dict[str, Any]:
    """Retrieve paginated query history with filtering and sorting."""
    page = max(1, page)
    page_size = min(max(1, page_size), 100)

    query = db.query(QueryLog).filter(QueryLog.company_id == company_id)

    if status and status.strip() and status != "all":
        query = query.filter(QueryLog.answer_status == status.strip().lower())

    if search and search.strip():
        q_term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(QueryLog.query_text).like(q_term),
                func.lower(QueryLog.query_id).like(q_term),
            )
        )

    if start_date or end_date or days:
        start_dt, end_dt = parse_date_range(start_date, end_date, days)
        query = query.filter(
            QueryLog.created_at >= start_dt,
            QueryLog.created_at <= end_dt,
        )

    total = query.count()
    total_pages = max(1, (total + page_size - 1) // page_size)

    offset = (page - 1) * page_size
    records = query.order_by(desc(QueryLog.created_at)).offset(offset).limit(page_size).all()

    pagination = {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }

    return {
        "company_id": company_id,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "pagination": pagination,
        "queries": [r.to_dict() for r in records],
    }
