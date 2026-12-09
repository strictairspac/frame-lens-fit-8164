from dataclasses import dataclass
import re

from app.errors import BusinessError
from app.jsoncodec import MAX_RECORDS, digest, dump, integer, load, object_value

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")


@dataclass(frozen=True)
class Change:
    id: str
    sequence: int
    record: dict
    withdrawn: bool

    @classmethod
    def parse(cls, raw):
        event = object_value(raw, "change")
        if set(event) - {"id", "sequence", "record", "withdrawn"}:
            raise BusinessError("Change has unknown fields")
        key = event.get("id")
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise BusinessError("Invalid record ID")
        sequence = integer(event.get("sequence"), "sequence", 1)
        withdrawal = event.get("withdrawn", False)
        if type(withdrawal) is not bool:
            raise BusinessError("withdrawn must be boolean")
        record = object_value(event.get("record", {}) if withdrawal else event.get("record"), "record")
        if "id" in record and record["id"] != key:
            raise BusinessError("Record ID does not match event ID")
        if len(dump(record).encode("utf-8")) > 32768:
            raise BusinessError("Record is larger than 32 KiB")
        return cls(key, sequence, {**record, "id": key}, withdrawal)


def ingest(db, events):
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_RECORDS:
        raise BusinessError(f"Supply between 1 and {MAX_RECORDS} events")
    parsed = [Change.parse(value) for value in events]
    accepted, stale, duplicates = [], [], []
    for change in parsed:
        body = dump(change.record)
        row = db.execute("SELECT * FROM documents WHERE id=?", (change.id,)).fetchone()
        if row and change.sequence <= row["sequence"]:
            if change.sequence == row["sequence"]:
                if (row["body"], bool(row["withdrawn"])) != (body, change.withdrawn):
                    raise BusinessError("Same sequence describes different content",
                                        details={"id": change.id, "sequence": change.sequence})
                duplicates.append(change.id)
            else:
                stale.append(change.id)
            continue
        db.execute("INSERT INTO documents VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                   "sequence=excluded.sequence,body=excluded.body,withdrawn=excluded.withdrawn",
                   (change.id, change.sequence, body, change.withdrawn))
        db.execute("INSERT INTO changes(document_id,sequence,body,withdrawn) VALUES (?,?,?,?)",
                   (change.id, change.sequence, body, change.withdrawn))
        accepted.append(change.id)
    return {"accepted": accepted, "stale": stale, "duplicates": duplicates}


def rows_at_head(db):
    return [(row["id"], row["sequence"], load(row["body"])) for row in db.execute(
        "SELECT id,sequence,body FROM documents WHERE withdrawn=0 ORDER BY id")]


def change_number(db):
    return db.execute("SELECT COALESCE(MAX(change_no), 0) FROM changes").fetchone()[0]


def snapshot_digest(records):
    return digest([[key, sequence, body] for key, sequence, body in records])
