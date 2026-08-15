from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from threadreels.providers import BrowserLLMClient, ImageRequest, ProviderError


class ProviderTests(unittest.TestCase):
    def test_rejects_empty_prompt_before_network(self):
        with TemporaryDirectory() as tmp:
            client = BrowserLLMClient("http://127.0.0.1:1", timeout=0.01)
            with self.assertRaisesRegex(ProviderError, "prompt cannot be empty"):
                client.generate(ImageRequest("   "), Path(tmp) / "out.png")

    def test_rejects_unknown_aspect_before_network(self):
        with TemporaryDirectory() as tmp:
            client = BrowserLLMClient("http://127.0.0.1:1", timeout=0.01)
            with self.assertRaisesRegex(ProviderError, "unsupported aspect"):
                client.generate(ImageRequest("demo", aspect="wide"), Path(tmp) / "out.png")


if __name__ == "__main__":
    unittest.main()
