from app.domain import contracts
from app.domain.contracts import COMMANDS
from app.domain.workflow import apply
from app.errors import BusinessError, Conflict
from app.inventory import change_number, ingest, rows_at_head, snapshot_digest
from app.jsoncodec import dump, object_value, text
from app.policies import get, stage
from app.releases import publish, require_generation
from app.search import context_for, execute


def operate(db, actor, command, payload, expected):
    command = text(command, "command", 70)
    if command not in COMMANDS:
        raise BusinessError("Unknown business operation")
    viewer_commands = getattr(contracts, "VIEWER_COMMANDS", ())
    publisher_commands = getattr(contracts, "PUBLISHER_COMMANDS", set(COMMANDS) - set(viewer_commands))
    if command in publisher_commands:
        actor.require("publish")
    elif command not in viewer_commands:
        actor.require("edit")
    request = object_value(payload, "operation payload")
    current = require_generation(db, expected)
    if current is None:
        raise BusinessError("Publish a catalog before applying operations")
    current_records = rows_at_head(db)
    if current["high_water"] != change_number(db) or current["checksum"] != snapshot_digest(current_records):
        raise Conflict("A draft differs from the live release. Publish it explicitly before operating.")
    revision = current["revision"]
    policy = get(db, revision)
    try:
        result = object_value(apply(command, request, [row[2] for row in current_records],
                                    policy, context_for(actor, current, request)), "operation result")
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise BusinessError(str(error)[:300]) from error
    changes = result.get("changes", [])
    if not isinstance(changes, list):
        raise BusinessError("Business operation must emit a list of changes")
    versions = {row[0]: row[1] for row in db.execute("SELECT id,sequence FROM documents")}
    events = []
    for row in changes:
        item = dict(object_value(row, "emitted record"))
        key = item.get("id")
        withdrawal = item.pop("withdrawn", False)
        sequence = versions.get(key, 0) + 1
        versions[key] = sequence
        events.append({"id": key, "sequence": sequence, "record": item, "withdrawn": withdrawal})
    if events:
        ingest(db, events)
    if "policy" in result:
        proposed = object_value(result["policy"], "emitted policy")
        revision = stage(db, proposed, actor.name)["revision"]
        if revision != current["revision"]:
            actor.require("publish")
    if events or revision != current["revision"]:
        # Validate supported query shapes before atomic mutation publication.
        from app.domain.contracts import DEMOS
        updated = [row[2] for row in rows_at_head(db)]
        policy = get(db, revision)
        for query, _ in DEMOS:
            execute(query, updated, policy, context_for(actor, current, query))
        current = publish(db, revision, expected, actor.name)
    response = object_value(result.get("response", {}), "operation response")
    dump(response)
    return {"response": response, "changed": [event["id"] for event in events],
            "generation": current["generation"], "revision": current["revision"]}
