"""Exercise administrator transition ordering without modifying accounts."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "turnkey-sudoadmin"


class SudoAdminPromptOrderTests(unittest.TestCase):
    def run_transition(self, mode, *, cancel=False, fail_apply=False, disable=False,
                       hook=False, firstboot=False, fresh=False, fail_hook=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = root / "calls"
            helper = root / "setpass.py"
            helper.write_text(
                "#!/bin/bash\n"
                "if [[ $2 == --prompt-fd=3 ]]; then\n"
                "  [[ $CANCEL == 1 ]] && exit 130\n"
                "  printf '%s' \"$TEST_PASSWORD\" >&3; exit 0\n"
                "fi\n"
                "IFS= read -r password\n"
                "[[ $password == \"$TEST_PASSWORD\" ]] || exit 9\n"
                "printf 'apply %s %s\\n' \"$1\" \"$3\" >> \"$CALLS\"\n"
                "[[ $FAIL_APPLY == 1 ]] && exit 7\n"
                "exit 0\n"
            )
            helper.chmod(0o755)
            transition = root / "sudoadmin-transition"
            if hook:
                transition.write_text('#!/bin/sh\necho "hook $1" >> "$CALLS"\n[ "$FAIL_HOOK" != 1 ]\n')
                transition.chmod(0o755)
            mocked = [
                "install_sudo", "create_user", "passwordless_sudo", "inithooks_sudoadmin",
                "setup_initfence", "update_confconsole_services", "ssh_authorizedkeys_inithook",
                "ssh_authorizedkeys_merge", "user_state", "permitrootlogin_ssh", "set_sshrootbanner",
                "restart_sshd", "set_status",
            ]
            overrides = "\n".join(f'{name}() {{ echo "{name} $*" >> "$CALLS"; }}' for name in mocked)
            overrides += '\nid() { echo 0; }\npasswd() { if [[ $1 == -S ]]; then echo "$2 L"; else echo "passwd $*" >> "$CALLS"; fi; }\n'
            overrides += '\ngetent() { [[ $FRESH != 1 ]]; }\n'
            text = SCRIPT.read_text().replace("/usr/lib/inithooks/bin/setpass.py", str(helper))
            text = text.replace("/usr/lib/inithooks/bin/sudoadmin-transition", str(transition))
            text = text.replace(">/dev/tty", ">/dev/null")
            self.assertEqual(text.count("case $1 in"), 1)
            text = text.replace("case $1 in", overrides + "\ncase $1 in")
            fixture = root / "turnkey-sudoadmin"
            fixture.write_text(text)
            env = dict(os.environ, CALLS=str(calls), CANCEL=str(int(cancel)),
                       FAIL_APPLY=str(int(fail_apply)), TEST_PASSWORD="Synthetic $ password",
                       TURNKEY_SUDOADMIN_FIRSTBOOT=str(int(firstboot)), FRESH=str(int(fresh)),
                       FAIL_HOOK=str(int(fail_hook)))
            args = ["bash", "-e", str(fixture), mode]
            if disable:
                args.append("--disable-setpass")
            result = subprocess.run(args, env=env, text=True, capture_output=True)
            return result, calls.read_text().splitlines() if calls.exists() else []

    def test_cancellation_changes_nothing_in_either_direction(self):
        for mode in ("on", "off"):
            with self.subTest(mode=mode):
                result, calls = self.run_transition(mode, cancel=True)
                self.assertEqual(result.returncode, 130)
                self.assertEqual(calls, [])

    def test_fresh_password_is_applied_before_privileges_or_mode_change(self):
        for mode, user in (("on", "admin"), ("off", "root")):
            with self.subTest(mode=mode):
                result, calls = self.run_transition(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                applied = calls.index(f"apply {user} --transition={mode}")
                for prefix in ("passwordless_sudo", "inithooks_sudoadmin", "user_state", "permitrootlogin_ssh"):
                    for index, call in enumerate(calls):
                        if call.startswith(prefix):
                            self.assertLess(applied, index)
                self.assertNotIn("Synthetic $ password", result.stdout + result.stderr + "\n".join(calls))

    def test_failed_password_setup_keeps_prior_mode(self):
        for mode in ("on", "off"):
            with self.subTest(mode=mode):
                result, calls = self.run_transition(mode, fail_apply=True)
                self.assertEqual(result.returncode, 7)
                self.assertFalse(any(call.startswith(("inithooks_sudoadmin", "user_state", "permitrootlogin_ssh", "passwordless_sudo")) for call in calls))
                self.assertIn("administrator mode was not switched", result.stderr)

    def test_firstboot_skip_keeps_existing_no_prompt_path(self):
        for mode in ("on", "off"):
            with self.subTest(mode=mode):
                result, calls = self.run_transition(mode, disable=True, cancel=True, hook=True, firstboot=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(call.startswith("apply ") for call in calls))
                self.assertTrue(any(call.startswith("inithooks_sudoadmin") for call in calls))

    def test_runtime_no_password_is_rejected_before_mutation(self):
        for mode in ("on", "off"):
            result, calls = self.run_transition(mode, disable=True, hook=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [])

    def test_fresh_admin_is_relocked_if_password_sync_fails(self):
        result, calls = self.run_transition("on", fail_apply=True, fresh=True, hook=True)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(calls.count("passwd -l admin"), 2)
        self.assertFalse(any(call.startswith("inithooks_sudoadmin") for call in calls))

    def test_service_hook_follows_password_and_failure_relocks_target(self):
        for mode, user in (("on", "admin"), ("off", "root")):
            result, calls = self.run_transition(mode, hook=True, fail_hook=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertLess(calls.index(f"apply {user} --transition={mode}"), calls.index(f"hook {mode}"))
            self.assertIn(f"passwd -l {user}", calls)
            self.assertFalse(any(call.startswith("inithooks_sudoadmin") for call in calls))


if __name__ == "__main__":
    unittest.main()
