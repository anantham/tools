from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from threadreels.config import ConfigError, load_project


class ConfigTests(unittest.TestCase):
    def write(self, root: Path, body: str) -> Path:
        path = root / "threadreels.toml"
        path.write_text(body, encoding="utf-8")
        return path

    def test_loads_and_orders_reels(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.write(root, """
[project]
name = "Demo"
[[reels]]
id = "second"
title = "Second"
arc = "a"
order = 2
script = "vo/second.txt"
[[reels]]
id = "first"
title = "First"
arc = "a"
order = 1
script = "vo/first.txt"
""")
            project = load_project(path)
            self.assertEqual([reel.id for reel in project.reels], ["first", "second"])
            self.assertEqual(project.path("raw"), (root / "raw").resolve())

    def test_rejects_paths_outside_project(self):
        with TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), """
[project]
name = "Demo"
[[reels]]
id = "escape"
title = "Escape"
script = "../private.txt"
""")
            with self.assertRaisesRegex(ConfigError, "escapes the project root"):
                load_project(path)

    def test_rejects_duplicate_ids(self):
        with TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), """
[project]
name = "Demo"
[[reels]]
id = "same"
title = "One"
script = "vo/one.txt"
[[reels]]
id = "same"
title = "Two"
script = "vo/two.txt"
""")
            with self.assertRaisesRegex(ConfigError, "duplicate reel id"):
                load_project(path)


if __name__ == "__main__":
    unittest.main()
