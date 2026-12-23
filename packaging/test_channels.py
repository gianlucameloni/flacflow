"""Exercise the release update without modifying the checkout."""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from channels import ROOT, prepare


class StableChannels(unittest.TestCase):
    def test_unraid_uses_saved_audio_limit(self):
        template = ET.parse(ROOT / "container/unraid/my-FlacFlow.xml")
        self.assertIsNone(template.find("./Config[@Target='MAX_ENCODERS']"))

    def test_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "flacflow.zip"
            with ZipFile(archive, "w") as bundle:
                bundle.writestr("FlacFlow/VERSION", "3.42.7\n")
            result = prepare(ROOT, archive, "3.42.7")
            self.assertEqual(set(result), {"README.md", "compose.yaml", "container/unraid/my-FlacFlow.xml", "docs/guide/deploy.md"})
            for name, text in result.items():
                self.assertIn("3.42.7", text)
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text)
            self.assertEqual(prepare(root, None, None), result)
            with self.assertRaises(ValueError):
                prepare(root, archive, "3.42.8")
            (root / "compose.yaml").write_text(result["compose.yaml"].replace("3.42.7", "3.42.6"))
            with self.assertRaises(ValueError):
                prepare(root, None, None)


if __name__ == "__main__":
    unittest.main()
