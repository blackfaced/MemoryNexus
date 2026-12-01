"""Exercise the same workers shipped to Finder, with isolated user data."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]


class RelocatableApp(unittest.TestCase):
    def test_installed_bundle_uses_existing_ledger_after_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'state'
            state.mkdir()
            ledger = root / 'existing feedback.sqlite'
            (state / 'paths.json').write_text(json.dumps({'feedback_ledger': str(ledger)}))
            env = {**os.environ, 'XIAOMO_STATE': str(state), 'PYTHONDONTWRITEBYTECODE': '1'}
            env.pop('XIAOMO_LEDGER', None)
            subprocess.run(['bash', str(ROOT / 'build.sh'), str(root / 'build')], check=True)
            app = root / 'build/小魔.app'
            def call(script, request):
                out = subprocess.check_output([sys.executable, '-B', str(script)],
                    input=json.dumps(request)+'\n', text=True, cwd=root, env=env)
                result = json.loads(out)
                self.assertTrue(result['ok'], result)
                return result

            # An existing v1 vote predates the timing feature.
            call(ROOT / 'feedback.py', dict(op='like', scene='桌面空闲了一会儿', line='伸个懒腰'))
            app = app.rename(root / 'another location.app')
            with (app / 'Contents/Info.plist').open('rb') as stream:
                info = plistlib.load(stream)
            self.assertEqual(info['CFBundleIdentifier'], 'local.xiaomo.desktop-pet')
            self.assertNotIn('XiaoMoRoot', info)
            script = app / 'Contents/Resources/workers/feedback.py'
            status = call(script, dict(op='status'))
            self.assertEqual((status['pending'], status['timingTotal']), (1, 0))
            event = dict(id=str(uuid.uuid4()), kind='idle', source='desktop', topic='',
                         activity='idle', period='afternoon')
            call(script, dict(op='like', scene='桌面空闲了一会儿', line='伸个懒腰', impression=event))
            reopened = call(script, dict(op='status'))
            self.assertEqual((reopened['pending'], reopened['timingTotal']), (1, 1))
            self.assertTrue(ledger.is_file())
            subprocess.run(['codesign','--verify','--strict',str(app)], check=True)
