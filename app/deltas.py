from app.errors import Conflict
from app.inventory import change_number
from app.jsoncodec import integer
from app.releases import active


def changes_page(db, after, ceiling=None, limit=25):
    cursor = integer(after, "after")
    limit = integer(limit, "limit", 1, 100)
    head = change_number(db)
    ceiling = head if ceiling is None else integer(ceiling, "ceiling")
    if cursor > ceiling or ceiling > head:
        raise Conflict("Change cursor does not belong to this draft")
    published = active(db)
    published_water = published["high_water"] if published else 0
    events = db.execute(
        "SELECT change_no, document_id, sequence, withdrawn FROM changes "
        "WHERE change_no>? AND change_no<=? ORDER BY change_no LIMIT ?",
        (cursor, ceiling, limit + 1),
    ).fetchall()
    page = [{"change": row["change_no"], "id": row["document_id"], "sequence": row["sequence"],
             "withdrawn": bool(row["withdrawn"]), "after_publication": row["change_no"] > published_water}
            for row in events[:limit]]
    return {"changes": page, "after": page[-1]["change"] if page else cursor,
            "ceiling": ceiling, "has_more": len(events) > limit,
            "published_generation": published["generation"] if published else 0}
