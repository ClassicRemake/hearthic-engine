import hashlib
import json
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import hearthic_data
from classic import catalogue


class CardDataTests(unittest.TestCase):
    def test_reference_catalogue(self):
        # Compare normalized records, independent of JSON whitespace and field order.
        cards, aliases = catalogue._read()
        for records, digest in (
            (cards, "ab787dff93a365c5bf7aab235873f2f8ff2f2df32fcb5f1239218fbf617df628"),
            (aliases, "0e2874a15cfa569fa33b88cb039b690a36689f93f51ae7f177fbd0b02aef74cc"),
        ):
            self.assertEqual(list(records), sorted(records))
            payload = json.dumps(records, sort_keys=True).encode()
            self.assertEqual(hashlib.sha256(payload).hexdigest(), digest)

    def test_unexpected_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unexpected data"):
            hearthic_data.build_catalogue(b"[]")

    def test_missing_or_damaged_cache_gives_setup_command(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, {"HEARTHIC_DATA_DIR": temp}):
            with self.assertRaisesRegex(RuntimeError, "python -m hearthic_data"):
                catalogue._read()
            hearthic_data.catalogue_path().write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "python -m hearthic_data"):
                catalogue._read()
