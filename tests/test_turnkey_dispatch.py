import pathlib
import subprocess
import tempfile
import unittest


class DispatchTests(unittest.TestCase):
    def test_dispatcher_preserves_arguments_and_legacy_shortcuts(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / 'bin/turnkey').read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'hub').write_text('#!/bin/sh\nprintf "hub:%s\\n" "$*"\n')
            (root / 'reconfigure').write_text('#!/bin/sh\nprintf "reconfigure\\n"\n')
            (root / 'cli').write_text('#!/bin/sh\nprintf "cli:%s\\n" "$*"\n')
            (root / 'id').write_text('#!/bin/sh\necho 0\n')
            for item in root.iterdir(): item.chmod(0o755)
            source = source.replace('/usr/lib/inithooks/bin/hubservices.py', str(root / 'hub'))
            source = source.replace('/usr/lib/inithooks/bin/turnkey-reconfigure', str(root / 'reconfigure'))
            source = source.replace('/usr/lib/confconsole/turnkey.py', str(root / 'cli'))
            script = root / 'dispatcher'; script.write_text(source); script.chmod(0o755)
            import os
            env = dict(os.environ, PATH=str(root) + ':' + os.environ['PATH'])
            def run(*args): return subprocess.run([str(script), *args], env=env, text=True, capture_output=True)
            self.assertEqual(run('connect').stdout, 'hub:--relink\n')
            self.assertEqual(run('reconfigure').stdout, 'reconfigure\n')
            self.assertEqual(run('status', '--json').stdout, 'cli:status --json\n')
            self.assertEqual(run('connect', 'extra').returncode, 2)
            (root / 'id').write_text('#!/bin/sh\necho 1000\n')
            self.assertEqual(run('connect').returncode, 1)
            (root / 'cli').unlink()
            self.assertIn('Install or update', run('status').stderr)
