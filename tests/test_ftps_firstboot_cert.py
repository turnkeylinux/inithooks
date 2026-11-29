"""Exercise the first-boot FTPS gate without changing system services."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / 'bin/ftps-firstboot-cert.py'
spec = importlib.util.spec_from_file_location('ftps_gate', SOURCE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class FTPSFirstbootGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.link = root / 'pure-ftpd.pem'
        self.marker = root / 'state/pending'
        self.link.symlink_to(gate.CERT)

    @staticmethod
    def result(code=0, stdout=''):
        return subprocess.CompletedProcess([], code, stdout, '')

    @patch.object(gate.subprocess, 'run')
    def test_enabled_service_prepares_and_activates(self, run):
        run.side_effect = [self.result(), self.result(0, 'enabled\n'), self.result()]
        gate.prepare(self.link, self.marker)
        self.assertEqual(self.link.readlink(), Path(gate.PENDING))
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        self.assertFalse(gate.ready(self.marker))
        gate.mark_ready(self.marker)
        self.assertTrue(gate.ready(self.marker))
        gate.activate(self.link, self.marker)
        self.assertEqual(self.link.readlink(), Path(gate.CERT))
        self.assertFalse(self.marker.exists())
        self.assertEqual(run.call_args_list[-1].args[0], ['systemctl', 'restart', 'pure-ftpd'])

    @patch.object(gate.subprocess, 'run')
    def test_disabled_service_stays_stopped(self, run):
        run.side_effect = [self.result(), self.result(1, 'disabled\n')]
        gate.prepare(self.link, self.marker)
        gate.mark_ready(self.marker)
        gate.activate(self.link, self.marker)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(self.link.readlink(), Path(gate.CERT))
        self.assertFalse(self.marker.exists())

    @patch.object(gate.subprocess, 'run')
    def test_failed_restart_retains_marker_and_retry_works(self, run):
        run.side_effect = [self.result(), self.result(0, 'enabled\n'),
                           subprocess.CalledProcessError(1, 'systemctl'),
                           self.result(0, 'enabled\n'), self.result()]
        gate.prepare(self.link, self.marker)
        gate.mark_ready(self.marker)
        with self.assertRaises(subprocess.CalledProcessError):
            gate.activate(self.link, self.marker)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.link.readlink(), Path(gate.CERT))
        gate.activate(self.link, self.marker)
        self.assertFalse(self.marker.exists())

    @patch.object(gate.subprocess, 'run')
    def test_custom_link_is_preserved(self, run):
        self.link.unlink()
        self.link.symlink_to('/custom/certificate.pem')
        with self.assertRaises(RuntimeError):
            gate.prepare(self.link, self.marker)
        self.assertEqual(self.link.readlink(), Path('/custom/certificate.pem'))
        self.assertFalse(self.marker.exists())
        run.assert_not_called()

    @patch.object(gate.subprocess, 'run')
    def test_existing_pending_target_fails_before_mutation(self, run):
        sentinel = Path(self.temp.name) / 'existing-pending.pem'
        sentinel.write_text('keep')
        with patch.object(gate, 'PENDING', str(sentinel)):
            with self.assertRaises(RuntimeError):
                gate.prepare(self.link, self.marker)
        self.assertEqual(sentinel.read_text(), 'keep')
        self.assertEqual(self.link.readlink(), Path(gate.CERT))
        self.assertFalse(self.marker.exists())
        run.assert_not_called()

    @patch.object(gate.subprocess, 'run')
    def test_unknown_enabled_state_keeps_marker(self, run):
        run.side_effect = [self.result(), self.result(1, '')]
        gate.prepare(self.link, self.marker)
        gate.mark_ready(self.marker)
        with self.assertRaises(RuntimeError):
            gate.activate(self.link, self.marker)
        self.assertTrue(self.marker.exists())

    @patch.object(gate.subprocess, 'run')
    def test_unvalidated_certificate_cannot_activate(self, run):
        run.return_value = self.result()
        gate.prepare(self.link, self.marker)
        with self.assertRaises(RuntimeError):
            gate.activate(self.link, self.marker)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.link.readlink(), Path(gate.PENDING))

    @patch.object(gate.subprocess, 'run')
    def test_certificate_validation_checks_embedded_and_separate_keys(self, run):
        run.side_effect = [self.result(0, b'public\n'), self.result(0, b'public\n'),
                           self.result(0, b'wrong-embedded\n')]
        with self.assertRaises(RuntimeError):
            gate.validate_certificate()
        self.assertEqual(run.call_count, 3)

    @patch.object(gate.subprocess, 'run')
    def test_certificate_validation_accepts_matching_keys(self, run):
        run.return_value = self.result(0, b'public\n')
        gate.validate_certificate()
        self.assertEqual(run.call_count, 3)


if __name__ == '__main__':
    unittest.main()
