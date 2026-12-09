from app.errors import Conflict
from app.jsoncodec import digest, dump, integer, load, text


def append(db, actor, action, generation, details):
    return db.execute(
        "INSERT INTO journal(actor,action,generation,details) VALUES (?,?,?,?)",
        (actor, action, generation, dump(details)),
    ).lastrowid


def recent(db, after=0, limit=50):
    integer(after, "after")
    integer(limit, "limit", 1, 100)
    return [{**row, "details": load(row["details"])} for row in db.execute(
        "SELECT * FROM journal WHERE event>? ORDER BY event LIMIT ?", (after, limit))]


def once(db, actor, key, action, payload, operation):
    key = text(key, "idempotency key", 96)
    identity = digest([action, payload])
    saved = db.execute("SELECT fingerprint,response FROM requests WHERE actor=? AND key=?",
                       (actor, key)).fetchone()
    if saved is not None:
        if saved["fingerprint"] != identity:
            raise Conflict("Idempotency key belongs to different content")
        return load(saved["response"])
    result = operation()
    db.execute("INSERT INTO requests VALUES (?,?,?,?)", (actor, key, identity, dump(result)))
    return result
