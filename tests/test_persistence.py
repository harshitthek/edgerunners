"""Unit tests for explicit read-only save loading and atomic save writing."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from engine import (
    ValidationError,
    dumps_state,
    initial_state,
    load_state_file,
    save_state_atomic,
)


class PersistenceTests(unittest.TestCase):
    def test_atomic_save_and_read_only_load_round_trip(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state_atomic(
                path,
                state,
                expected_repo="example/edgerunners",
                expected_repo_id="400",
            )
            raw = path.read_bytes()
            self.assertEqual(raw, dumps_state(state).encode("utf-8"))
            self.assertNotIn(b"\r", raw)
            self.assertTrue(raw.endswith(b"\n"))

            loaded = load_state_file(
                path,
                expected_repo="example/edgerunners",
                expected_repo_id="400",
            )
            self.assertEqual(loaded, state)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_load_rejects_corrupt_save_without_modifying_bytes(self) -> None:
        bad_payloads = [
            b"",
            b"\xff\xfe",
            b'{"a": 1, "a": 2}\n',
            b'{"version": 1.0}\n',
            b"{}\n",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, payload in enumerate(bad_payloads):
                with self.subTest(case=idx):
                    path = Path(tmp) / f"bad_{idx}.json"
                    path.write_bytes(payload)
                    with self.assertRaises(ValidationError) as ctx:
                        load_state_file(path)
                    self.assertEqual(ctx.exception.reason, "invalid_state")
                    self.assertEqual(path.read_bytes(), payload)

    def test_load_rejects_repo_mismatch_and_directory(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state_atomic(path, state)
            with self.assertRaises(ValidationError) as ctx:
                load_state_file(path, expected_repo="other/repo")
            self.assertEqual(ctx.exception.reason, "invalid_state")

            with self.assertRaises(ValidationError) as ctx_id:
                load_state_file(path, expected_repo_id="999")
            self.assertEqual(ctx_id.exception.reason, "invalid_state")

            with self.assertRaises(OSError):
                load_state_file(tmp)

    def test_save_invalid_state_leaves_existing_file_and_dir_clean(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state_atomic(path, state)
            original = path.read_bytes()

            with self.assertRaises(ValidationError):
                save_state_atomic(path, {})

            with self.assertRaises(ValidationError):
                save_state_atomic(path, state, expected_repo="wrong/repo")

            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_failed_replace_preserves_original_and_cleans_temp(self) -> None:
        first = initial_state("example/edgerunners", "400", 1800000000)
        second = initial_state("example/edgerunners", "400", 1800000050)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state_atomic(path, first)
            original = path.read_bytes()

            with mock.patch("engine.persistence.os.replace", side_effect=OSError("replace failed")):
                with self.assertRaises(OSError):
                    save_state_atomic(path, second)

            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_failed_fsync_preserves_original_and_cleans_temp(self) -> None:
        first = initial_state("example/edgerunners", "400", 1800000000)
        second = initial_state("example/edgerunners", "400", 1800000050)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state_atomic(path, first)
            original = path.read_bytes()

            with mock.patch("engine.persistence.os.fsync", side_effect=OSError("fsync failed")):
                with self.assertRaises(OSError):
                    save_state_atomic(path, second)

            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_symlink_refused_if_supported(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real.json"
            link = Path(tmp) / "link.json"
            save_state_atomic(real, state)
            try:
                os.symlink(real, link)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks not permitted in this environment.")
            with self.assertRaises(OSError):
                load_state_file(link)
            with self.assertRaises(OSError):
                save_state_atomic(link, state)

    def test_symlink_refused_via_mock_lstat(self) -> None:
        state = initial_state("example/edgerunners", "400", 1800000000)
        fake_link = SimpleNamespace(st_mode=stat.S_IFLNK | 0o777)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "state.json"
            with mock.patch("engine.persistence.os.lstat", return_value=fake_link):
                with self.assertRaises(OSError):
                    load_state_file(target)
                with mock.patch("engine.persistence.os.replace") as replace_mock:
                    with self.assertRaises(OSError):
                        save_state_atomic(target, state)
                    replace_mock.assert_not_called()
            self.assertEqual(list(Path(tmp).iterdir()), [])
