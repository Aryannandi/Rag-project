from app.ingestion import load_doc, get_all_chunks
from sentence_transformers import SentenceTransformer
import numpy as np
from datetime import datetime, date
import logging

logger = logging.getLogger(__name__)

model = SentenceTransformer("all-MiniLM-L6-v2")

# Built once and reused for every query instead of re-reading and
# re-embedding the knowledge base on each call.
_index_cache = None


def _get_index():
    global _index_cache

    if _index_cache is None:
        documents = load_doc()
        all_chunks = get_all_chunks(documents)

        texts = [
            f"{chunk['heading']} {chunk['body']}".strip()
            for chunk in all_chunks
        ]

        chunk_embeddings = model.encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        _index_cache = (all_chunks, chunk_embeddings)

    return _index_cache


def retrieve_chunks(query, top_k=7):
    all_chunks, chunk_embeddings = _get_index()

    query_embedding = model.encode(
        query,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )

    scores = chunk_embeddings @ query_embedding
    top_indices = list(np.argsort(scores)[::-1][:top_k])

    # Multi-source damage/return questions must see both policy documents
    # even when top-k similarity alone misses one of them.
    query_lower = query.lower()

    needs_damage_exception = (
        ("final sale" in query_lower or "final-sale" in query_lower)
        and any(
            word in query_lower
            for word in ["damaged", "broken", "defective", "wrong"]
        )
    )

    selected_indices = list(top_indices)

    if needs_damage_exception:
        required_files = {
            "03-final-sale-and-promotions.md",
            "04-damaged-or-wrong-items.md",
        }

        for i, chunk in enumerate(all_chunks):
            if (
                chunk["file_name"] in required_files
                and i not in selected_indices
            ):
                selected_indices.append(i)

    return [
        {
            **all_chunks[i],
            "score": float(scores[i]),
        }
        for i in selected_indices
    ]


def apply_precedence(results):
    usable_results = []

    for result in results:
        metadata = result["metadata"]

        if metadata.get("customer_answering") is False:
            continue

        if metadata.get("status") in {"superseded", "draft", "archived"}:
            continue

        if metadata.get("policy_authority") == "none":
            continue

        usable_results.append(result)

    usable_results.sort(
        key=lambda result: (
            result["metadata"].get("status") == "active",
            result["metadata"].get("policy_authority") == "official",
            result["score"],
        ),
        reverse=True,
    )

    return usable_results


def _to_date(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()


def apply_applicability(results, order_date=None):
    parsed_order_date = _to_date(order_date)
    applicable_results = []

    for result in results:
        effective_date = _to_date(result["metadata"].get("effective_date"))

        if (
            effective_date is None
            or parsed_order_date is None
            or parsed_order_date >= effective_date
        ):
            applicable_results.append(result)

    # Preserve relevance/precedence order from apply_precedence.
    return applicable_results


if __name__ == "__main__":
    results = retrieve_chunks("How long do I have to return an item?")
    final_results = apply_precedence(results)

    for result in final_results:
        print("FILE:", result["file_name"])
        print("HEADING:", result["heading"])
        print("STATUS:", result["metadata"].get("status"))
        print("AUTHORITY:", result["metadata"].get("policy_authority"))
        print("EFFECTIVE DATE:", result["metadata"].get("effective_date"))
        print("SCORE:", round(result["score"], 4))
        print("-" * 40)
