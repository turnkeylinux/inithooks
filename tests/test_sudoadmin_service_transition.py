"""Check optional service fencing around real administrator-switch control flow."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "turnkey-sudoadmin"


class ServiceTransitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.log = root / "calls"
        self.helper = root / "transition"
        self.helper.write_text(
            '#!/bin/bash\necho "$1 $2${4:+ $4}" >> "$CALLS"\n'
            '[[ "${FAIL_PHASE:-}" != "$1" ]]\n'
        )
        self.helper.chmod(0o755)
        fake_id = root / "id"
        fake_id.write_text('#!/bin/sh\necho 0\n')
        fake_id.chmod(0o755)
        program = SOURCE.read_text().replace(
            "/usr/lib/inithooks/bin/sudoadmin-service-transition", str(self.helper)
        ).replace("/run/lock/turnkey-sudoadmin.lock", str(root / "lock"))
        commands = ("install_sudo", "create_user", "passwordless_sudo", "inithooks_sudoadmin",
                    "setup_initfence", "update_confconsole_services", "ssh_authorizedkeys_inithook",
                    "ssh_authorizedkeys_merge", "user_state", "permitrootlogin_ssh",
                    "set_sshrootbanner", "restart_sshd", "set_status", "prompt_target_password",
                    "set_prompted_password")
        overrides = "\n".join(
            f'{name}() {{ echo "{name} $*" >> "$CALLS"; '
            f'[[ "${{FAIL_MUTATION:-}}" != {name} ]]; }}'
            for name in commands
        )
        self.script = root / "sudoadmin"
        self.script.write_text(program.replace("case $1 in", overrides + "\ncase $1 in"))
        self.env = dict(os.environ, CALLS=str(self.log), PATH=f"{root}:{os.environ['PATH']}")

    def invoke(self, direction, option="--disable-setpass", approval="", **extra):
        args = ["bash", str(self.script), direction]
        if option:
            args.append(option)
        if approval:
            args.append(approval)
        result = subprocess.run(args,
                                env={**self.env, **extra}, capture_output=True, text=True)
        return result, self.log.read_text().splitlines() if self.log.exists() else []

    def test_both_directions_fence_before_changes_and_finish_afterwards(self):
        for direction in ("on", "off"):
            with self.subTest(direction=direction):
                self.log.unlink(missing_ok=True)
                result, calls = self.invoke(direction)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls[0], f"prepare {direction}")
                self.assertEqual(calls[-1], f"finish {direction}")
                self.assertTrue(any(call.startswith("user_state ") for call in calls))

    def test_prepare_failure_prevents_account_changes(self):
        result, calls = self.invoke("on", FAIL_PHASE="prepare")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, ["prepare on", "failed on"])

    def test_failure_during_switch_calls_service_recovery(self):
        result, calls = self.invoke("off", FAIL_MUTATION="user_state")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls[0], "prepare off")
        self.assertEqual(calls[-1], "failed off")
        self.assertNotIn("finish off", calls)

    def test_firstboot_and_servers_without_the_hook_keep_existing_flow(self):
        result, calls = self.invoke("on", _TURNKEY_SUDOADMIN_FIRSTBOOT="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call.startswith(("prepare", "finish", "failed")) for call in calls))
        self.log.unlink()
        self.helper.unlink()
        result, calls = self.invoke("off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call.startswith(("prepare", "finish", "failed")) for call in calls))

    def test_explicit_samba_approval_is_forwarded_only_for_preserved_password(self):
        approval = "--enable-disabled-samba-account"
        result, calls = self.invoke("off", approval=approval)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0], "prepare off " + approval)
        self.log.unlink()
        result, calls = self.invoke("off", option="", approval=approval)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call.startswith("user_state") for call in calls))

    def test_failed_prompted_password_precedes_unlock_and_ssh_restart(self):
        for direction in ("on", "off"):
            with self.subTest(direction=direction):
                self.log.unlink(missing_ok=True)
                result, calls = self.invoke(direction, option="", FAIL_MUTATION="set_prompted_password")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("failed " + direction, calls)
                self.assertFalse(any(call.startswith("user_state") for call in calls))
                self.assertFalse(any(call.startswith("restart_sshd") for call in calls))

    def test_transition_capability_is_available(self):
        result = subprocess.run(["bash", str(self.script), "--supports-service-transition"],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
