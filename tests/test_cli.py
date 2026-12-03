import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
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

    def test_delete_requires_confirmation(self):
        with patch("wwan_x1.cli.request", return_value=None) as request, \
             patch("wwan_x1.cli.sys.stdin") as stdin, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            stdin.isatty.return_value = False
            self.assertEqual(main(["delete-card", "A"]), 1)
            stdin.isatty.return_value = True
            stdin.readline.return_value = "\n"
            self.assertEqual(main(["delete-card", "A"]), 1)
            request.assert_not_called()
            stdin.readline.return_value = "yes\n"
            self.assertEqual(main(["delete-card", "A"]), 0)
            request.assert_called_once_with("DeleteCard", "A", True)
            stdin.isatty.return_value = False
            self.assertEqual(main(["delete-card", "B", "--yes"]), 0)
            request.assert_called_with("DeleteCard", "B", True)
