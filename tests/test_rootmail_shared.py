import unittest
from unittest.mock import patch
from libinithooks import rootmail


class RootMailTests(unittest.TestCase):
    def test_custom_alias_is_never_changed(self):
        with patch.object(rootmail.onboarding, 'load', return_value={'notification_choice': 'admin@example.org'}), \
             patch.object(rootmail.onboarding, 'read_text', return_value='root: someoneelse@example.org\n'), \
             patch.object(rootmail.os.path, 'exists', return_value=False), \
             patch.object(rootmail.subprocess, 'run') as run:
            self.assertEqual('custom', rootmail.status()['state'])
            with self.assertRaises(ValueError):
                rootmail.set_forwarding(False)
            run.assert_not_called()

    def test_missing_contact_is_never_changed(self):
        with patch.object(rootmail.onboarding, 'load', return_value={}), \
             patch.object(rootmail.onboarding, 'read_text', return_value='root: root\n'), \
             patch.object(rootmail.subprocess, 'run') as run:
            self.assertEqual('missing_contact', rootmail.status()['state'])
            with self.assertRaises(ValueError):
                rootmail.set_forwarding(True)
            run.assert_not_called()

    def test_helper_failure_propagates(self):
        import subprocess
        with patch.object(rootmail, 'status', return_value={'state': 'enabled', 'address': 'admin@example.org'}), \
             patch.object(rootmail.onboarding, 'notification_choice'), \
             patch.object(rootmail.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'helper')):
            with self.assertRaises(subprocess.CalledProcessError):
                rootmail.set_forwarding(False)
