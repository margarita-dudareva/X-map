import json
import os
import tempfile
import unittest

from core.plan_session import PlanSession


class TestPlanSession(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = PlanSession(os.path.join(self.tmp.name, "s"))

    def write(self, **kw):
        meta = dict(plan_path=None, source_image=None, dirty=True, floor=1, objects=3)
        meta.update(kw)

        def save(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"x": 1}, f)
        self.session.write(save, **meta)

    def test_empty_session_has_no_meta(self):
        self.assertIsNone(self.session.read_meta())

    def test_write_and_read(self):
        self.write(plan_path="/a/b.plan.json", dirty=True, objects=5)
        meta = self.session.read_meta()
        self.assertEqual(meta["plan_path"], "/a/b.plan.json")
        self.assertTrue(meta["dirty"])
        self.assertEqual(meta["objects"], 5)
        self.assertTrue(os.path.exists(self.session.plan_file))

    def test_overwrite_keeps_latest(self):
        self.write(dirty=True)
        self.write(dirty=False)
        self.assertFalse(self.session.read_meta()["dirty"])

    def test_broken_meta_is_ignored(self):
        self.write()
        with open(self.session.meta_file, "w") as f:
            f.write("{не json")
        self.assertIsNone(self.session.read_meta())

    def test_missing_plan_file_is_ignored(self):
        self.write()
        os.remove(self.session.plan_file)
        self.assertIsNone(self.session.read_meta())

    def test_clear(self):
        self.write()
        self.session.clear()
        self.assertIsNone(self.session.read_meta())
        self.session.clear()  # повторно — без ошибок


if __name__ == "__main__":
    unittest.main()
