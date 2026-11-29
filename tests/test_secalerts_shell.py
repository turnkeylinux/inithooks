"""Check notification configuration when cron-apt has no local config."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class SecurityAlertsShellTest(unittest.TestCase):
    def test_signup_retries_daily_only_until_hub_responds(self):
        bin_dir = Path(__file__).resolve().parents[1] / 'bin'
        source = (bin_dir / 'secalerts.sh').read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for period in ('hourly', 'daily'):
                (root / f'cron.{period}').mkdir()
                source = source.replace(f'/etc/cron.{period}/', f'{root}/cron.{period}/')
            curl = root / 'curl'
            curl.write_text('#!/bin/sh\nprintf %s "$HTTP_STATUS"\nexit "$CURL_STATUS"\n')
            curl.chmod(0o755)
            retry = root / 'secalerts-retry'
            retry.write_bytes((bin_dir / retry.name).read_bytes())
            retry.chmod(0o755)
            script = root / 'secalerts.sh'
            script.write_text(source.replace('/etc/apt/apt.conf.d/01turnkey', str(root / 'no-apt-config')))
            version = root / 'turnkey-version'
            version.write_text('#!/bin/sh\nprintf "%s\\n" turnkey-core\n')
            version.chmod(0o755)
            env = dict(os.environ, PATH=f'{root}:/usr/bin:/bin', CURL_STATUS='28', HTTP_STATUS='000')
            signup = ['bash', str(script), 'test@example.net', '--newsletter-only']
            job = root / 'cron.daily/enable_secalerts'
            for status in ('200', '401', '429', '503'):
                with self.subTest(status=status):
                    subprocess.run(signup, env=env, check=True)
                    self.assertEqual(list((root / 'cron.hourly').iterdir()), [])
                    self.assertTrue(os.access(job, os.X_OK))

                    subprocess.run([str(job)], env=dict(env, CURL_STATUS='0', HTTP_STATUS=status), check=True)
                    self.assertFalse(job.exists())

    def test_new_and_existing_aliases_rebuild_database(self):
        script = (Path(__file__).resolve().parents[1] / 'bin/secalerts.sh').read_text()
        functions = script.split('if [[ "$#"')[0]
        with tempfile.TemporaryDirectory() as directory:
            alias = Path(directory) / 'aliases'
            marker = Path(directory) / 'rebuilt'
            functions = functions.replace('/etc/aliases', str(alias))
            command = functions + f'\nnewaliases() {{ touch "{marker}"; }}\n'
            for email in ('first@example.net', 'next&name@example.net'):
                marker.unlink(missing_ok=True)
                result = subprocess.run(['bash', '-e', '-c', command + 'configure_alias root "$1"', '_', email], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(marker.exists())
                self.assertEqual(alias.read_text().strip(), f'root:    {email}')

    def test_missing_cron_apt_config_is_not_an_error(self):
        script = (Path(__file__).resolve().parents[1] / 'bin/secalerts.sh').read_text()
        functions = script.split('if [[ "$#"')[0]
        with tempfile.TemporaryDirectory() as directory:
            config = str(Path(directory) / 'config')
            functions = functions.replace('/etc/cron-apt/config', config)
            result = subprocess.run(
                ['bash', '-e', '-c', functions + '\nconfigure_cronapt MAILON output\n'],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
