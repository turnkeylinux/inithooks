"""Exercise password synchronization without changing local accounts."""

import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "setpass", Path(__file__).resolve().parents[1] / "bin" / "setpass.py"
)
setpass = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setpass)


class SetpassSyncTests(unittest.TestCase):
    def run_setpass(self, args, installed, prompt=None, failure=None):
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            if failure is not None and len(calls) == failure:
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 0)

        dialog = types.ModuleType("libinithooks.dialog_wrapper")
        dialog.Dialog = lambda title: types.SimpleNamespace(get_password=lambda *args: prompt)
        with patch.object(sys, "argv", ["setpass.py", *args]), \
             patch.object(setpass.os.path, "exists", return_value=installed), \
             patch.object(setpass.subprocess, "run", side_effect=run), \
             patch.dict(sys.modules, {"libinithooks.dialog_wrapper": dialog}):
            setpass.main()
        return calls

    def test_no_hook_changes_only_unix_password(self):
        calls = self.run_setpass(["root", "--pass=Test pass $42"], False)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ["chpasswd"])
        self.assertEqual(calls[0][1]["input"], "root:Test pass $42\n")

    def test_capability_probe_changes_no_password(self):
        self.assertEqual(self.run_setpass(["--supports-password-sync"], False), [])
        self.assertEqual(self.run_setpass(["--supports-password-transition"], False), [])

    def test_prompt_only_writes_private_fd_without_changing_accounts(self):
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as result:
            calls = self.run_setpass(["root", f"--prompt-fd={result.fileno()}"], True, prompt="Test pass $42")
            result.seek(0)
            self.assertEqual(result.read(), "Test pass $42")
            self.assertEqual(calls, [])

    def test_stdin_transition_reaches_correct_hook_without_secret_arguments(self):
        with patch.object(sys, "stdin", io.StringIO("Test pass $42\n")):
            calls = self.run_setpass(["root", "--pass-stdin", "--transition=off"], True)
        self.assertEqual(calls[0][1]["input"], "root:Test pass $42\n")
        self.assertEqual(calls[1][0], ["/usr/lib/inithooks/bin/setpass-sync", "root", "off"])
        self.assertEqual(calls[1][1]["input"], "Test pass $42\n")
        self.assertNotIn("Test pass $42", repr(calls[1][0]))

    def test_mismatched_transition_and_multiline_stdin_fail(self):
        with self.assertRaises(SystemExit):
            self.run_setpass(["admin", "--pass=Test42", "--transition=off"], True)
        with patch.object(sys, "stdin", io.StringIO("first\nsecond\n")):
            with self.assertRaises(SystemExit):
                self.run_setpass(["root", "--pass-stdin", "--transition=off"], True)

    def test_preseeded_and_interactive_passwords_reach_hook_on_stdin(self):
        for args, prompt in [(["root", "--pass=Test pass $42"], None), (["admin"], "Test pass $42")]:
            with self.subTest(args=args):
                calls = self.run_setpass(args, True, prompt)
                self.assertEqual(calls[1][0], ["/usr/lib/inithooks/bin/setpass-sync", args[0]])
                self.assertEqual(calls[1][1]["input"], "Test pass $42\n")
                self.assertTrue(calls[1][1]["check"])

    def test_hook_failure_is_not_silently_successful(self):
        with self.assertRaises(SystemExit) as error:
            self.run_setpass(["root", "--pass=Test42"], True, failure=2)
        self.assertEqual(error.exception.code, 1)

    def test_newline_is_rejected_before_changing_unix_password(self):
        with self.assertRaises(SystemExit) as error:
            self.run_setpass(["root", "--pass=bad\nvalue"], True)
        self.assertEqual(error.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
