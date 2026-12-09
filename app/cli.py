from pathlib import Path
import logging
import signal
import sys

from app.access import cli_actor, from_environment
from app.cli_args import parser
from app.errors import BusinessError, PayloadTooLarge
from app.http_api import create_server
from app.jsoncodec import MAX_BODY, dump, load, object_value
from app.service import CatalogService


def input_file(path):
    if path == "-":
        raw = sys.stdin.buffer.read(MAX_BODY + 1)
    else:
        with Path(path).open("rb") as handle:
            raw = handle.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise PayloadTooLarge("JSON input exceeds 1 MiB")
    return object_value(load(raw))


def stop_server(_signum, _frame):
    raise KeyboardInterrupt


def command_handler(args, service, actor):
    command = args.command
    if command == "serve":
        tokens = from_environment()
        if args.seed:
            service.seed()
        previous_handler = signal.signal(signal.SIGTERM, stop_server)
        with create_server((args.host, args.port), service, tokens) as server:
            print(dump({"status": "listening", "port": server.server_port}), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return None
            finally:
                signal.signal(signal.SIGTERM, previous_handler)
    if command in {"seed", "profile", "demo", "status"}:
        return getattr(service, command)()
    if command == "releases":
        return service.info(actor)
    if command == "deltas":
        return service.deltas(actor, args.after, args.ceiling, args.limit)
    if command == "audit":
        return {"events": service.events(actor, args.after)}
    if command == "measurements":
        return service.measurements(actor, args.generation)
    body = input_file(args.input)
    if command == "search":
        return service.search(actor, body, args.observe)
    if command == "preview":
        return service.preview(actor, body)
    if command == "feedback":
        return service.add_feedback(actor, body)
    if command == "review":
        return service.review(actor, body)
    return service.edit(actor, command, body, args.key)


def main(argv=None):
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    try:
        actor = cli_actor(args.actor, args.role)
        service = CatalogService(args.db)
        result = command_handler(args, service, actor)
        if result is not None:
            print(dump(result))
    except BusinessError as error:
        print(dump(error.body()), file=sys.stderr)
        return 2
    except (ValueError, OSError) as error:
        print(dump({"error": "configuration", "message": str(error)}), file=sys.stderr)
        return 2
    return 0
