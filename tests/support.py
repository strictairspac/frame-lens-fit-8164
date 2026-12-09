import tempfile
import unittest
from pathlib import Path

from app.access import Actor
from app.domain.contracts import DEMOS
from app.service import CatalogService

PUBLISHER = Actor("test-publisher", "publisher")
EDITOR = Actor("test-editor", "editor")
VIEWER = Actor("demo-viewer", "viewer")
PREVIEWER = Actor("demo-viewer", "editor")


def nonempty_example():
    return next((query, expected) for query, expected in DEMOS if expected is not None)


class CatalogCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="catalog-tests-")
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "catalog.sqlite3"
        self.catalog = CatalogService(self.database)

    def seed(self):
        return self.catalog.seed()["generation"]

    def edit(self, action, payload, key, actor=PUBLISHER):
        return self.catalog.edit(actor, action, payload, key)
