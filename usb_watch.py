#!/usr/bin/env python3
"""Read-only USB keyboard arrivals. No key logging, injection or blocking."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import time

# Fixed read-only query: classify Keyboard devnodes by their actual parent chain.
# No invocation of user-provided text as PowerShell, no elevation or device changes.
QUERY = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$rows = @()
$devices = @(Get-PnpDevice -PresentOnly -Class Keyboard -ErrorAction Stop)
foreach ($device in $devices) {
  $chain = @([string]$device.InstanceId)
  $cursor = [string]$device.InstanceId
  $complete = $true
  for ($depth = 0; $depth -lt 12; $depth++) {
    if ($cursor -like 'USB\*') { break }
    try {
      $parent = (Get-PnpDeviceProperty -InstanceId $cursor -KeyName 'DEVPKEY_Device_Parent' -ErrorAction Stop).Data
    } catch { $complete = $false; break }
    if (-not $parent) { break }
    if ($chain -contains [string]$parent) { $complete = $false; break }
    $chain += [string]$parent
    $cursor = [string]$parent
  }
  if ($depth -ge 12) { $complete = $false }
  $rows += @{id=[string]$device.InstanceId; name=[string]$device.FriendlyName; parents=$chain; complete=$complete}
}
ConvertTo-Json -Depth 5 -InputObject $rows -Compress
'''


def safe(value):
    return ''.join(c if c.isprintable() else f'\\u{ord(c):04x}' for c in str(value))


def is_usb_keyboard(device):
    parents = [str(node).upper() for node in device.get('parents', [])]
    # A Bluetooth controller may itself sit on USB; that doesn't make its
    # Bluetooth keyboard a direct USB HID function.
    if any(node.startswith(('BTH', 'BLUETOOTH\\')) for node in parents):
        return False
    return any(node.startswith('USB\\') for node in parents)


def read_snapshot():
    result = subprocess.run(['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive',
                             '-Command', QUERY], capture_output=True, timeout=40)
    if result.returncode:
        # Don't dump hardware serial numbers from PowerShell diagnostics.
        raise RuntimeError('Windows PnP query failed. Check PnpDevice availability and permissions; baseline was not updated.')
    rows = json.loads(result.stdout.decode('utf-8-sig'))
    if not isinstance(rows, list) or not all(isinstance(d, dict) and d.get('id') for d in rows):
        raise RuntimeError('Unexpected PnP response; baseline was not updated.')
    return rows


class Watcher:
    def __init__(self):
        self.previous = None

    def update(self, snapshot):
        # Incomplete ancestry is reported, not silently classified as non-USB.
        unknown = [d for d in snapshot if not d.get('complete', True) and not is_usb_keyboard(d)]
        current = {d['id'].upper(): d for d in snapshot if is_usb_keyboard(d)}
        events = []
        if self.previous is None:
            events.append({'kind': 'BASELINE', 'count': len(current)})
        else:
            for key in current.keys() - self.previous.keys():
                events.append({'kind': 'NEW_USB_KEYBOARD', 'device': current[key]})
            unknown_ids = {d['id'].upper() for d in unknown}
            for key in self.previous.keys() - current.keys() - unknown_ids:
                events.append({'kind': 'REMOVED_USB_KEYBOARD', 'device': self.previous[key]})
            # Keep uncertain previous entries until a later conclusive observation.
            for key in unknown_ids & self.previous.keys():
                current[key] = self.previous[key]
        if unknown:
            events.append({'kind': 'UNRESOLVED', 'count': len(unknown)})
        events.append({'kind': 'SNAPSHOT', 'count': len(current)})
        self.previous = current
        return events


def describe(event):
    kind = event['kind']
    if kind == 'BASELINE':
        return f"BASELINE: USB-клавиатур сейчас {event['count']}. Это наблюдение, не список доверенных."
    if kind == 'NEW_USB_KEYBOARD':
        return 'NEW USB KEYBOARD: ' + safe(event['device']['name']) + '\n  Проверь, что подключил. Обычная клавиатура или USB-приёмник тоже вызовет событие.'
    if kind == 'REMOVED_USB_KEYBOARD':
        return 'REMOVED: ' + safe(event['device']['name'])
    if kind == 'UNRESOLVED':
        return f"UNKNOWN: не удалось определить подключение {event['count']} клавиатур. Это не сигнал безопасности."
    return f"USB-клавиатур в наблюдении: {event['count']}"


def main(argv=None):
    parser = argparse.ArgumentParser(description='USB keyboard observer; notifications only, no protection guarantee.')
    parser.add_argument('--demo', action='store_true', help='fictional replay, no hardware query')
    parser.add_argument('--once', action='store_true', help='read one snapshot')
    parser.add_argument('--interval', type=float, default=3)
    parser.add_argument('--jsonl', action='store_true')
    args = parser.parse_args(argv)
    if args.interval < 0 or (not args.demo and args.interval < 1):
        parser.error('interval >= 1 in live mode, >= 0 in demo')
    if not args.demo and sys.platform != 'win32':
        parser.error('live mode needs Windows; --demo works anywhere')
    print('DEMO / REPLAY: ВЫМЫШЛЕННЫЕ УСТРОЙСТВА' if args.demo else
          'LIVE / WINDOWS: read-only PnP. Нажатия не читаются. Устройства не блокируются.', file=sys.stderr)
    frames = iter(json.loads(Path(__file__).with_name('demo.json').read_text(encoding='utf-8'))) if args.demo else None
    watcher = Watcher()
    try:
        while True:
            if frames is not None:
                snapshot = next(frames, None)
                if snapshot is None:
                    break
            else:
                snapshot = read_snapshot()
            for event in watcher.update(snapshot):
                event.update(demo=args.demo, time=datetime.now().astimezone().isoformat(timespec='seconds'))
                print(json.dumps(event, ensure_ascii=True) if args.jsonl else describe(event), flush=True)
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as error:
        print('Наблюдение недоступно: ' + safe(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
