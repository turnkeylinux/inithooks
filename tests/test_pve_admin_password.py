"""Exercise PVE firstboot password inheritance with isolated account fixtures."""

import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "turnkey-sudoadmin"
HASH = "$6$synthetic-salt$synthetic-password-hash"


class PveAdminPasswordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.passwd = self.root / "passwd.fixture"
        self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
        self.marker = self.root / "lxc"
        self.marker.touch()
        self.calls = self.root / "calls"
        self.captured = self.root / "captured"
        for name, body in {
            "id": "echo 0\n",
            "getent": "[ \"${FAIL_GETENT:-0}\" != 1 ] || exit 1\nprintf 'root:%s:%s:%s:%s:%s:%s:%s:\\n' \"$ROOT_HASH\" \"${ROOT_LAST-20000}\" \"${ROOT_MIN-0}\" \"${ROOT_MAX-99999}\" \"${ROOT_WARN-7}\" \"${ROOT_INACTIVE-}\" \"${ROOT_EXPIRES-}\"\n",
            "chpasswd": "cat > \"$CAPTURED\"\n[ \"${FAIL_COPY:-0}\" != 1 ]\n",
            "chage": "echo \"chage $*\" >> \"$CALLS\"\n[ \"${FAIL_AGE_RESTORE:-0}\" != 1 ] || [ \"$1\" != -d ]\n",
            "passwd": "echo \"passwd $*\" >> \"$CALLS\"\n",
            "usermod": "echo \"usermod $*\" >> \"$CALLS\"\n",
        }.items():
            path = self.root / name
            path.write_text("#!/bin/sh\n" + body)
            path.chmod(0o755)
        program = SOURCE.read_text().replace(
            "/var/lib/turnkey-info/inithooks.service/lxc", str(self.marker)
        ).replace("/var/lib/inithooks/pve-admin-password", str(self.root / "state")
        ).replace("/etc/passwd", str(self.passwd))
        commands = ("install_sudo", "passwordless_sudo", "inithooks_sudoadmin", "setup_initfence",
                    "update_confconsole_services", "ssh_authorizedkeys_inithook", "ssh_authorizedkeys_merge",
                    "permitrootlogin_ssh", "set_sshrootbanner", "restart_sshd", "set_status")
        overrides = "\n".join(f'{name}() {{ echo "{name} $*" >> "$CALLS"; }}' for name in commands)
        overrides += '\ncreate_user() { grep -q "^admin:" "$PASSWD_FIXTURE" || echo "admin:x:1000:1000::/home/admin:/bin/bash" >> "$PASSWD_FIXTURE"; }\n'
        self.script = self.root / "sudoadmin"
        self.script.write_text(program.replace("case $1 in", overrides + "\ncase $1 in"))
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", CALLS=str(self.calls),
                        CAPTURED=str(self.captured), PASSWD_FIXTURE=str(self.passwd), ROOT_HASH=HASH,
                        _TURNKEY_SUDOADMIN_FIRSTBOOT="1")

    def invoke(self, mode="on", **extra):
        return subprocess.run(["bash", "-x", str(self.script), mode, "--disable-setpass"],
                              env={**self.env, **extra}, capture_output=True, text=True)

    def test_provisioned_hash_is_copied_before_root_lock_without_trace_leak(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.captured.read_text(), "admin:" + HASH + "\n")
        self.assertNotIn(HASH, result.stdout + result.stderr)
        self.assertIn("passwd --lock root", self.calls.read_text())
        self.assertFalse((self.root / "state/pending").exists())

    def test_locked_and_key_only_root_do_not_copy_a_password(self):
        for root_hash in ("!" + HASH, "*", ""):
            with self.subTest(root_hash=root_hash):
                self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
                self.captured.unlink(missing_ok=True)
                result = self.invoke(ROOT_HASH=root_hash)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.captured.exists())
                self.assertFalse((self.root / "state/pending").exists())

    def test_preexisting_admin_and_non_lxc_are_not_overwritten(self):
        self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\nadmin:x:1000:1000::/home/admin:/bin/bash\n")
        self.assertEqual(self.invoke().returncode, 0)
        self.assertFalse(self.captured.exists())
        self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
        self.marker.unlink()
        self.assertEqual(self.invoke().returncode, 0)
        self.assertFalse(self.captured.exists())

    def test_expired_and_invalid_account_or_password_state_is_not_copied(self):
        cases = ({"ROOT_EXPIRES": "1"}, {"ROOT_EXPIRES": "0"},
                 {"ROOT_EXPIRES": "invalid"}, {"ROOT_LAST": "1", "ROOT_MAX": "1"},
                 {"ROOT_LAST": "0"}, {"ROOT_LAST": "invalid"}, {"ROOT_MAX": "invalid"},
                 {"ROOT_MIN": "invalid"}, {"ROOT_WARN": "invalid"}, {"ROOT_INACTIVE": "invalid"})
        for options in cases:
            with self.subTest(options=options):
                self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
                self.captured.unlink(missing_ok=True)
                result = self.invoke(**options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.captured.exists())

    def test_unexpired_account_and_disabled_password_aging_are_copied(self):
        for options in ({"ROOT_EXPIRES": "99999", "ROOT_LAST": "20000", "ROOT_MAX": "99999"},
                        {"ROOT_LAST": "", "ROOT_MAX": "", "ROOT_MIN": "", "ROOT_WARN": ""}):
            with self.subTest(options=options):
                self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
                self.captured.unlink(missing_ok=True)
                result = self.invoke(**options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.captured.read_text(), "admin:" + HASH + "\n")
                self.assertIn("chage -E 1 admin", self.calls.read_text())
                self.assertNotIn("usermod --expiredate  admin", self.calls.read_text())

    def test_failed_copy_stops_before_lock_and_retry_finishes(self):
        result = self.invoke(FAIL_COPY="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("passwd --lock root", self.calls.read_text())
        self.assertTrue((self.root / "state/pending").exists())
        self.assertNotIn(HASH, result.stdout + result.stderr)
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.captured.read_text(), "admin:" + HASH + "\n")
        self.assertIn("passwd --lock root", self.calls.read_text())
        self.assertFalse((self.root / "state/pending").exists())

    def test_future_expirations_and_password_policy_are_preserved(self):
        today = int(time.time() // 86400)
        last = str(today - 1)
        expiry = str(today + 2)
        result = self.invoke(ROOT_LAST=last, ROOT_MIN="1", ROOT_MAX="3", ROOT_WARN="2",
                             ROOT_INACTIVE="4", ROOT_EXPIRES=expiry)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"chage -d {last} -m 1 -M 3 -W 2 -I 4 -E {expiry} admin", self.calls.read_text())
        self.assertNotIn("usermod --expiredate  admin", self.calls.read_text())

    def test_failed_age_restore_stops_before_root_lock_and_retries(self):
        result = self.invoke(FAIL_AGE_RESTORE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("passwd --lock root", self.calls.read_text())
        self.assertTrue((self.root / "state/pending").exists())
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("passwd --lock root", self.calls.read_text())
        self.assertFalse((self.root / "state/pending").exists())

    def test_root_mode_and_runtime_switch_do_not_inherit_password(self):
        self.assertEqual(self.invoke("off").returncode, 0)
        self.assertFalse(self.captured.exists())
        self.assertEqual(self.invoke(_TURNKEY_SUDOADMIN_FIRSTBOOT="0").returncode, 0)
        self.assertFalse(self.captured.exists())


if __name__ == "__main__":
    unittest.main()
