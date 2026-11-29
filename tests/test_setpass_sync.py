"""Exercise password synchronization without changing local accounts."""

import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


SPEC = importlib.util.spec_from_file_location(
    "setpass", Path(__file__).resolve().parents[1] / "bin" / "setpass.py"
)
setpass = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setpass)


class SetpassSyncTests(unittest.TestCase):
    def run_setpass(self, args, installed, prompt=None, failure=None, stdin=None):
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            if failure is not None and len(calls) == failure:
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 0)

        def get_password(*args):
            if isinstance(prompt, BaseException):
                raise prompt
            return prompt

        dialog = types.ModuleType("libinithooks.dialog_wrapper")
        dialog.Dialog = lambda title: types.SimpleNamespace(get_password=get_password)
        with patch.object(sys, "argv", ["setpass.py", *args]), \
             patch.object(sys, "stdin", io.StringIO(stdin or "")), \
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

    def test_stdin_password_reaches_unix_and_sync_without_arguments(self):
        calls = self.run_setpass(["root", "--pass-stdin"], True, stdin="Test pass $42\n")
        self.assertEqual(calls[0][0], ["chpasswd"])
        self.assertEqual(calls[0][1]["input"], "root:Test pass $42\n")
        self.assertEqual(calls[1][0], ["/usr/lib/inithooks/bin/setpass-sync", "root"])
        self.assertEqual(calls[1][1]["input"], "Test pass $42\n")

    def test_stdin_rejects_incomplete_or_multiline_input_before_changes(self):
        for data in ("", "missing newline", "first\nsecond\n", "bad\rvalue\n", "bad\0value\n"):
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.run_setpass(["root", "--pass-stdin"], True, stdin=data)

    def test_prompt_only_writes_private_fd_without_changing_accounts(self):
        stream = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = stream
        with patch.object(setpass.os, "dup", return_value=8), \
             patch.object(setpass.os, "fdopen", return_value=context):
            calls = self.run_setpass(["root", "--prompt-fd=3"], True, prompt="Test pass $42")
        self.assertEqual(calls, [])
        stream.write.assert_called_once_with("Test pass $42")

    def test_prompt_requires_private_fd_and_unambiguous_input(self):
        for args in (["root", "--prompt-fd=1"], ["root", "--prompt-fd=bad"],
                     ["root", "--prompt-fd=3", "--pass-stdin"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.run_setpass(args, True)

    def test_cancelled_prompt_propagates_without_applying_password(self):
        with self.assertRaises(SystemExit) as error:
            self.run_setpass(["root", "--prompt-fd=3"], True, prompt=SystemExit(130))
        self.assertEqual(error.exception.code, 130)


if __name__ == "__main__":
    unittest.main()
