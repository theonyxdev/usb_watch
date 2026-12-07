import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import usb_watch as u


class Tests(unittest.TestCase):
    def setUp(self):
        self.frames = json.loads(Path(__file__).with_name('demo.json').read_text(encoding='utf-8'))

    def test_arrival_and_removal(self):
        watcher = u.Watcher()
        kinds = [[e['kind'] for e in watcher.update(f)] for f in self.frames]
        self.assertEqual(kinds[0], ['BASELINE', 'SNAPSHOT'])
        self.assertIn('NEW_USB_KEYBOARD', kinds[1])
        self.assertEqual(kinds[2], ['SNAPSHOT'])
        self.assertIn('REMOVED_USB_KEYBOARD', kinds[3])

    def test_existing_keyboard_does_not_trigger_arrival(self):
        self.assertNotIn('NEW_USB_KEYBOARD', [e['kind'] for e in u.Watcher().update(self.frames[1])])

    def test_bluetooth_and_acpi_are_not_usb(self):
        self.assertFalse(u.is_usb_keyboard({'parents':['HID\\X','BTHENUM\\X']}))
        self.assertFalse(u.is_usb_keyboard({'parents':['HID\\X','BTHENUM\\X','USB\\BT_DONGLE']}))
        self.assertFalse(u.is_usb_keyboard(self.frames[0][0]))
        self.assertTrue(u.is_usb_keyboard(self.frames[1][1]))

    def test_case_insensitive_identity(self):
        watcher = u.Watcher()
        watcher.update(self.frames[1])
        frame = [dict(d, id=d['id'].lower()) for d in self.frames[1]]
        self.assertEqual([e['kind'] for e in watcher.update(frame)], ['SNAPSHOT'])

    def test_unknown_ancestry_is_not_silent(self):
        watcher = u.Watcher()
        watcher.update(self.frames[1])
        damaged = dict(self.frames[1][1], parents=['HID\\UNKNOWN'], complete=False)
        events = watcher.update([self.frames[0][0], damaged])
        self.assertIn('UNRESOLVED', [e['kind'] for e in events])
        self.assertNotIn('REMOVED_USB_KEYBOARD', [e['kind'] for e in events])
        self.assertEqual(events[-1]['count'], 1)

    def test_demo_cannot_read_or_type(self):
        out = io.StringIO()
        with patch.object(u, 'read_snapshot', side_effect=AssertionError('hardware accessed')), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(u.main(['--demo','--interval','0','--jsonl']), 0)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertTrue(all(row['demo'] for row in rows))
        self.assertEqual(sum(r['kind']=='NEW_USB_KEYBOARD' for r in rows), 1)

    def test_controls_are_escaped(self):
        self.assertEqual(u.safe('kbd\x1b[2J'), 'kbd\\u001b[2J')


if __name__ == '__main__':
    unittest.main()
