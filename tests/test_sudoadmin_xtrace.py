"""Exercise password handling under shell tracing without changing accounts."""

import os
from pathlib import Path
import select
import signal
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "turnkey-sudoadmin"
CANARY = "SyntheticTraceCanary-93!"


class SudoAdminTraceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        helper = root / "setpass.py"
        helper.write_text(
            "#!/usr/bin/python3\n"
            "import os, sys\n"
            f"secret = {CANARY!r}\n"
            "if sys.argv[-1] == '--prompt-fd=3':\n"
            "    if os.environ.get('CANCEL') == '1': sys.exit(130)\n"
            "    os.write(3, secret.encode())\n"
            "elif sys.argv[-1] == '--pass-stdin':\n"
            "    if sys.stdin.read() != secret + '\\n': sys.exit(42)\n"
            "    if os.environ.get('FAIL_APPLY') == '1': sys.exit(41)\n"
            "else: sys.exit(43)\n",
            encoding="utf-8",
        )
        helper.chmod(0o755)
        # The helper and terminal are isolated for this fixture; the actual
        # prompt/clear functions and transition code remain the source under test.
        program = SOURCE.read_text(encoding="utf-8")
        program = program.replace("/usr/lib/inithooks/bin/setpass.py", str(helper))
        program = program.replace(">/dev/tty", ">/dev/null")
        self.script = root / "turnkey-sudoadmin"
        self.script.write_text(program, encoding="utf-8")
        fake_id = root / "id"
        fake_id.write_text("#!/bin/sh\necho 0\n", encoding="utf-8")
        fake_id.chmod(0o755)

    def run_harness(self, action, *, inherit=False, extra=None):
        env = dict(os.environ)
        env.update(extra or {})
        args = ["bash"]
        if inherit:
            env["SHELLOPTS"] = "braceexpand:hashall:interactive-comments:xtrace"
        else:
            args.append("-x")
        args += ["-c", 'source "$1" status; ' + action, "fixture", str(self.script)]
        result = subprocess.run(args, capture_output=True, text=True, env=env, timeout=10)
        self.assertNotIn(CANARY, result.stdout)
        self.assertNotIn(CANARY, result.stderr)
        return result

    def test_explicit_and_inherited_tracing_do_not_expose_success_password(self):
        for inherit in (False, True):
            with self.subTest(inherit=inherit):
                result = self.run_harness(
                    'prompt_target_password root; set_prompted_password root; echo TRACE_RESTORED',
                    inherit=inherit,
                )
                self.assertEqual(result.returncode, 0)
                self.assertIn("+ echo TRACE_RESTORED", result.stderr)

    def test_failed_password_apply_returns_failure_without_exposing_secret(self):
        result = self.run_harness(
            'prompt_target_password root; set_prompted_password root; exit $?',
            extra={"FAIL_APPLY": "1"},
        )
        self.assertEqual(result.returncode, 41)

    def test_canceled_prompt_returns_130_without_exposing_secret(self):
        result = self.run_harness(
            'prompt_target_password root; exit $?', extra={"CANCEL": "1"},
        )
        self.assertEqual(result.returncode, 130)

    def test_traced_script_cancel_stops_before_either_transition(self):
        program = self.script.read_text(encoding="utf-8")
        # Replace only the first mutating step in each branch with a sentinel.
        # A broken cancellation cannot change the test machine's accounts.
        program = program.replace(
            "        install_sudo;", "        echo MUTATION_DETECTED; exit 91;", 1
        )
        program = program.replace(
            '        inithooks_sudoadmin "false";',
            "        echo MUTATION_DETECTED; exit 91;", 1,
        )
        guarded = Path(self.temp.name) / "guarded-sudoadmin"
        guarded.write_text(program, encoding="utf-8")
        for mode in ("on", "off"):
            for inherit in (False, True):
                env = dict(os.environ, CANCEL="1", PATH=self.temp.name + ":" + os.environ["PATH"])
                args = ["bash"]
                if inherit:
                    env["SHELLOPTS"] = "braceexpand:hashall:interactive-comments:xtrace"
                else:
                    args.append("-x")
                with self.subTest(mode=mode, inherit=inherit):
                    result = subprocess.run(
                        [*args, str(guarded), mode], capture_output=True,
                        text=True, env=env, timeout=10,
                    )
                    self.assertEqual(result.returncode, 130)
                    self.assertNotIn("MUTATION_DETECTED", result.stdout)
                    self.assertNotIn(CANARY, result.stdout + result.stderr)

    def test_error_after_prompt_clears_secret_before_exit_trace(self):
        result = self.run_harness('prompt_target_password root; exit 23')
        self.assertEqual(result.returncode, 23)

    def test_signal_after_prompt_does_not_expose_secret(self):
        action = 'source "$1" status >/dev/null; prompt_target_password root; echo READY; while :; do :; done'
        child = subprocess.Popen(
            ["bash", "-x", "-c", action, "fixture", str(self.script)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )
        try:
            readable, _, _ = select.select([child.stdout], [], [], 10)
            if not readable or child.stdout.readline().strip() != "READY":
                self.fail("Shell did not reach the post-prompt signal fixture")
            os.killpg(child.pid, signal.SIGTERM)
            stdout, stderr = child.communicate(timeout=10)
            self.assertNotEqual(child.returncode, 0)
            self.assertNotIn(CANARY, stdout)
            self.assertNotIn(CANARY, stderr)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
