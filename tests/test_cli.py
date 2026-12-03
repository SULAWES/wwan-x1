import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from wwan_x1.cli import main


class CardCommandTests(unittest.TestCase):
    def test_list_archive_and_restore(self):
        cards = [{"iccid": "A", "archived": False}, {"iccid": "B", "archived": True}]
        with patch("wwan_x1.cli.request", return_value=cards) as request:
            for args, expected in (([], cards[:1]), (["--archived"], cards[1:])):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(main(["--json", "cards", *args]), 0)
                    self.assertEqual(json.loads(output.getvalue()), expected)
            for cmd, method in (("archive-card", "ArchiveCard"), ("restore-card", "RestoreCard")):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(main([cmd, "B"]), 0)
                request.assert_called_with(method, "B")
