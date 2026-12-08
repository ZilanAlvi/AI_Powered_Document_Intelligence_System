from __future__ import annotations

from typing import Any

from app.db import repository
from app.services.retrieval.embedding import embed_query, to_pgvector


RESULT_COLUMNS = """
    c.id, c.content, c.chunk_type, c.page_number,
    d.id, d.filename,
    i.id, i.invoice_number, i.invoice_date, i.supplier_name, i.customer_name,
    i.total, i.currency, i.status
"""

FROM_CLAUSE = """
    from document_chunks c
    join documents d on d.id = c.document_id
    left join invoices i on i.id = c.invoice_id
"""


def _filters(filters: dict | None) -> tuple[str, list]:
    filters = filters or {}
    clauses, params = [], []

    simple = {
        "status": "i.status = %s",
        "invoice_number": "i.invoice_number = %s",
        "chunk_type": "c.chunk_type = %s",
        "document_id": "c.document_id = %s",
        "date_from": "i.invoice_date_parsed >= %s",
        "date_to": "i.invoice_date_parsed <= %s",
        "min_total": "i.total >= %s",
        "max_total": "i.total <= %s",
    }

    for key, clause in simple.items():
        if filters.get(key) not in (None, ""):
            clauses.append(clause)
            params.append(filters[key])

    for key, column in (("supplier", "i.supplier_name"), ("customer", "i.customer_name")):
        if filters.get(key):
            clauses.append(f"{column} ilike %s")
            params.append(f"%{filters[key]}%")

    if filters.get("document_ids"):
        clauses.append("c.document_id = any(%s::uuid[])")
        params.append([str(value) for value in filters["document_ids"]])

    return (" and ".join(clauses) or "true"), params


def _result(row, score: float, match: str) -> dict:
    return {
        "score": round(float(score), 4),
        "match": match,
        "content": row[1],
        "source": {
            "chunk_id": row[0],
            "chunk_type": row[2],
            "page": row[3],
            "document_id": str(row[4]),
            "filename": row[5],
            "invoice_id": str(row[6]) if row[6] else None,
            "invoice_number": row[7],
            "invoice_date": row[8],
            "supplier": row[9],
            "customer": row[10],
            "total": float(row[11]) if row[11] is not None else None,
            "currency": row[12],
            "status": row[13],
        },
    }


def _run(conn, query_fn):
    if conn is not None:
        return query_fn(conn)

    with repository.connect() as own:
        own.read_only = True
        return query_fn(own)


def semantic_search(query: str, limit: int = 10, filters: dict | None = None,
                    conn=None, query_vector: list[float] | None = None) -> list[dict]:
    vector = to_pgvector(query_vector if query_vector is not None else embed_query(query))
    where, params = _filters(filters)

    def run(connection):
        connection.execute(
            "set local hnsw.iterative_scan = relaxed_order; set local hnsw.ef_search = 100"
        )
        rows = connection.execute(
            f"""
            select {RESULT_COLUMNS}, 1 - (c.embedding <=> %s::vector) as score
            {FROM_CLAUSE}
            where {where}
            order by c.embedding <=> %s::vector
            limit %s
            """,
            [vector, *params, vector, limit],
        ).fetchall()

        return [_result(row, row[-1], "semantic") for row in rows]

    return _run(conn, run)


def keyword_search(query: str, limit: int = 10, filters: dict | None = None,
                   conn=None, match_all: bool = True) -> list[dict]:
    where, params = _filters(filters)

    tsquery = (
        "websearch_to_tsquery('simple', %s)"
        if match_all
        else "nullif(replace(plainto_tsquery('simple', %s)::text, '&', '|'), '')::tsquery"
    )

    def run(connection):
        rows = connection.execute(
            f"""
            select {RESULT_COLUMNS},
                   ts_rank(c.search_vector, {tsquery}) as score
            {FROM_CLAUSE}
            where c.search_vector @@ {tsquery}
              and {where}
            order by score desc
            limit %s
            """,
            [query, query, *params, limit],
        ).fetchall()

        return [_result(row, row[-1], "keyword") for row in rows]

    return _run(conn, run)


def hybrid_search(query: str, limit: int = 10, filters: dict | None = None,
                  rerank: bool = False, conn=None,
                  query_vector: list[float] | None = None) -> list[dict]:
    candidates = max(limit * 3, 20)

    def run(connection):
        semantic = semantic_search(query, candidates, filters, connection, query_vector)
        keyword = keyword_search(query, candidates, filters, connection, match_all=False)

        merged: dict[Any, dict] = {}

        for results in (semantic, keyword):
            for rank, result in enumerate(results, start=1):
                key = result["source"]["chunk_id"]
                entry = merged.setdefault(key, {**result, "score": 0.0, "found_by": []})
                entry["score"] += 1.0 / (60 + rank)
                entry["found_by"].append(result["match"])

        ranked = sorted(merged.values(), key=lambda item: item["score"], reverse=True)

        for item in ranked:
            item["match"] = "+".join(item.pop("found_by"))
            item["score"] = round(item["score"], 5)

        if rerank and ranked:
            ranked = _rerank(query, ranked)

        return ranked[:limit]

    return _run(conn, run)


def _rerank(query: str, results: list[dict]) -> list[dict]:
    try:
        from app.services.retrieval.ranking_service import rerank_documents
    except Exception:
        return results

    order = rerank_documents(query, [item["content"] for item in results], top_n=len(results))
    by_content = {}

    for item in results:
        by_content.setdefault(item["content"], item)

    return [by_content[text] for text in order if text in by_content]
