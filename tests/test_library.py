from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import library

REAL_RUN = subprocess.run


def meta(title="A title", channel="Chan", day="20260102"):
    return {"title": title, "channel": channel, "upload_date": day}


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.das = Path(folder.name) / "das"
        for patcher in (
                mock.patch.dict(os.environ, {"CONTENT_SUMMARIZER_DATA_DIR": folder.name}),
                mock.patch.object(library, "DAS_ROOT", str(self.das))):
            patcher.start()
            self.addCleanup(patcher.stop)
        # No test may reach the real DAS.
        patcher = mock.patch.object(library.subprocess, "run", side_effect=self.no_answer)
        self.run_ssh = patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def no_answer(args, **_kwargs):
        return subprocess.CompletedProcess(args, 255, b"", b"timed out")

    def add(self, video_id, text="words", **more):
        details = meta(**more)
        header = (f"Title: {details['title']}\nLink: https://youtu.be/{video_id}\n"
                  f"Channel: {details['channel']}")
        library.save(details, video_id, header, text)

    def titles(self, query):
        return [hit["fields"]["Title"] for hit in library.find(query)[1]]

    def test_names_are_safe_on_windows(self):
        for given, wanted in (
                ('a/b\\c:d*e?"f<g>|h', "a b c d e f g h"), ("..\\..\\x", "x"), ("../..", "none"),
                ("CON", "_CON"), ("nul.txt", "_nul.txt"), ("com1", "_com1"), ("Console", "Console"),
                ("dots... ", "dots"), ("a\u202egpj\x00\n b", "a gpj b"), ("", "none"),
                (None, "none"), ("$(calc) 'x' `y`", "$(calc) 'x' `y`"), ("日本 – é", "日本 – é"),
                ("x" * 99, "x" * 20), ("x" * 19 + "😀", "x" * 19), ("x" * 19 + ".y", "x" * 19)):
            self.assertEqual(library.safe_name(given, 20, "none"), wanted, repr(given))

    def test_a_video_is_kept_once_even_with_another_title(self):
        self.add("aaaaaaaaaaa", "first")
        self.add("aaaaaaaaaaa", "second", title="Renamed", channel="Other")
        self.add("AAAAAAAAAAA", "third", day=None)  # another video: the case counts
        names = sorted(p.name for p in library.root().glob("*/*"))
        self.assertEqual(names, ["2026-01-02 A title [aaaaaaaaaaa].txt",
                                 "undated A title [AAAAAAAAAAA].txt"])
        self.assertEqual(library.load("aaaaaaaaaaa")[1], "first")
        self.assertEqual(library.load("AAAAAAAAAAA")[1], "third")
        self.assertIsNone(library.load("bbbbbbbbbbb"))

    def test_a_damaged_file_is_replaced(self):
        self.add("aaaaaaaaaaa", "first")
        path = next(library.root().glob("*/*"))
        path.write_bytes(bytes(50))
        self.add("aaaaaaaaaaa", "second", title="Renamed", channel="Other")
        self.assertEqual(library.load("aaaaaaaaaaa")[1], "second")
        self.assertEqual(list(library.root().glob("*/*.txt")), [path])

    def test_the_best_match_comes_first(self):
        self.add("aaaaaaaaaaa", "the federal reserve and rates", title="Cooking")
        self.add("bbbbbbbbbbb", "rates went up", title="Federal rates")
        self.add("ccccccccccc", "restarted", title="Art of bread")
        self.assertEqual(self.titles("the video about federal rates"),
                         ["Federal rates", "Cooking"])
        self.assertEqual(self.titles("art"), ["Art of bread"])  # not "restarted"
        self.assertEqual(self.titles("restart"), ["Art of bread"])
        self.assertEqual(self.titles("breads"), ["Art of bread"])
        self.add("ddddddddddd", "a company in new york", title="Best car and GPU")
        for query in ("cars", "GPUs", "companies"):
            self.assertEqual(self.titles(query), ["Best car and GPU"])
        self.assertEqual(self.titles("news"), [])
        self.assertEqual(self.titles("what's that video about elephants"), [])
        self.assertEqual(self.titles("(["), self.titles(""))
        self.assertEqual(len(self.titles("")), 4)

    def test_the_list_is_bounded(self):
        for number in range(12):
            self.add(f"{number:011d}", "x" * 5000 + " same words")
        total, hits = library.find("same")
        self.assertEqual((total, len(hits)), (12, library.MAX_HITS))
        self.assertLess(max(len(hit["snippet"]) for hit in hits), 300)

    def test_a_das_that_is_off_is_asked_once_a_round_and_catches_up(self):
        self.add("aaaaaaaaaaa")
        self.add("bbbbbbbbbbb")
        with self.assertLogs(library.log, "WARNING"):
            library.sync()
        self.assertEqual(self.run_ssh.call_count, 1)
        self.run_ssh.side_effect = lambda args, **_k: subprocess.CompletedProcess(
            args, 0, b"SAVED\r\n", b"")
        library.sync()
        library.sync()
        self.assertEqual(self.run_ssh.call_count, 3)

    def test_one_refused_file_does_not_hold_up_the_others(self):
        self.add("aaaaaaaaaaa")
        self.add("bbbbbbbbbbb")
        answers = [b"BAD", b"SAVED"]
        self.run_ssh.side_effect = lambda args, **_k: subprocess.CompletedProcess(
            args, 0, answers.pop(0), b"")
        with self.assertLogs(library.log, "WARNING"):
            library.sync()
        self.assertEqual(len((library.root() / "on-das.txt").read_text().split()), 1)

    def test_no_name_is_on_the_command_line(self):
        self.add("aaaaaaaaaaa", title="$(calc) evil", channel="'; calc")
        with self.assertLogs(library.log, "WARNING"):
            library.sync()
        self.assertNotIn("calc", " ".join(self.run_ssh.call_args.args[0]))

    @unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
    def test_the_das_script_saves_and_never_overwrites(self):
        def local(args, **kwargs):
            return REAL_RUN(["powershell", "-NoProfile", "-Command", args[-1]], **kwargs)

        self.run_ssh.side_effect = local
        self.add("aaaaaaaaaaa", "日本 words", title="$(calc) 'q' [x] – 日本 😀", channel="C'h [1]")
        library.sync()
        mine = next(library.root().glob("*/*.txt"))
        there = self.das / mine.relative_to(library.root())
        self.assertEqual(there.read_bytes(), mine.read_bytes())
        self.assertEqual(len(list(self.das.rglob("*"))), 2)  # the folder and the file

        # A copy that was damaged on the way is not taken for the file.
        self.add("bbbbbbbbbbb", title="Damaged")
        self.run_ssh.side_effect = lambda args, input, **k: local(
            args, input=input.rsplit(b"\n", 2)[0] + b"\neA==\n", **k)
        with self.assertLogs(library.log, "WARNING"):
            library.sync()
        self.assertEqual(list(self.das.rglob("*Damaged*.txt")), [])
        self.run_ssh.side_effect = local
        library.sync()
        self.assertEqual(len(list(self.das.rglob("*Damaged*"))), 1)

        # Moved by hand and changed: found by its id, left as it is.
        moved = self.das / "Renamed [aaaaaaaaaaa].txt"
        there.rename(moved)
        moved.write_text("edited", encoding="utf-8")
        (library.root() / "on-das.txt").unlink()
        library.sync()
        self.assertEqual(moved.read_text(encoding="utf-8"), "edited")
        self.assertFalse(there.exists())
        self.assertIn("aaaaaaaaaaa", (library.root() / "on-das.txt").read_text())


if __name__ == "__main__":
    unittest.main()
