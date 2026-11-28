#!/usr/bin/env python3
"""Exercise hostname first boot without changing the test system."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


HOOK = Path(__file__).resolve().parents[1] / "firstboot.d" / "09hostname"


class HostnameTest(unittest.TestCase):
    def run_hook(self, requested):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hosts = root / "hosts"
            hosts.write_text("127.0.1.1 old-name\n")
            defaults = root / "defaults"
            defaults.write_text("INITHOOKS_CONF=" + shlex.quote(str(root / "preseed")) + "\n")
            (root / "preseed").write_text("HOSTNAME=" + shlex.quote(requested) + "\n")
            source = HOOK.read_text().replace("/etc/default/inithooks", str(defaults))
            source = source.replace("/etc/hosts", str(hosts))
            # The other absolute paths must not be touched by the fixture.
            for path in ("/etc/exim4/update-exim4.conf.conf", "/etc/printcap",
                         "/etc/hostname", "/etc/network/interfaces",
                         "/etc/ssh/ssh_host_rsa_key.pub", "/etc/ssh/ssh_host_dsa_key.pub",
                         "/etc/ssh/ssh_host_ecdsa_key.pub", "/etc/ssh/ssh_host_ed25519_key.pub",
                         "/etc/mailname", "/etc/postfix/main.cf", "/etc/motd",
                         "/etc/ssmtp/ssmtp.conf"):
                source = source.replace(path, str(root / "absent" / path.lstrip("/")))
            hook = root / "hook"
            hook.write_text(source)
            command = root / "hostname"
            command.write_text('#!/bin/sh\nif [ "$#" -eq 0 ]; then echo old-name; else printf "%s\\n" "$1" >> "$CALLS"; fi\n')
            command.chmod(0o755)
            before_inode = hosts.stat().st_ino
            result = subprocess.run(["bash", "-e", str(hook)], capture_output=True, text=True,
                                    env=dict(os.environ, PATH=str(root) + ":/usr/bin:/bin",
                                             CALLS=str(root / "calls")))
            calls = root / "calls"
            return result, hosts.read_text(), before_inode == hosts.stat().st_ino, calls.read_text() if calls.exists() else ""

    def test_matching_hostname_leaves_files_and_kernel_untouched(self):
        result, hosts, same_inode, calls = self.run_hook("old-name")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(hosts, "127.0.1.1 old-name\n")
        self.assertTrue(same_inode)
        self.assertEqual(calls, "")

    def test_changed_hostname_keeps_existing_replacement_behavior(self):
        result, hosts, same_inode, calls = self.run_hook("new-name")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(hosts, "127.0.1.1 new-name\n")
        self.assertFalse(same_inode)
        self.assertEqual(calls, "new-name\n")


if __name__ == "__main__":
    unittest.main()
