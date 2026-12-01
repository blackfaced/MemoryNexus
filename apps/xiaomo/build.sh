#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:-.}
mkdir -p "$out"
staging=$(mktemp -d "$out/.xiaomo-build.XXXXXXXX")
trap 'rm -rf "$staging"' EXIT
app="$staging/小魔.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources/workers"
/usr/bin/swiftc -target arm64-apple-macos14.0 -O -framework AppKit -framework SwiftUI \
    XiaoMo.swift WorkBoard.swift BoardSnapshot.swift ReminderPolicy.swift WindowDragArea.swift -o "$app/MacOS/XiaoMo"
cp companion.py corpus.py feedback.py harness_links.py harness_sources.py native_harnesses.py train.py workboard.py "$app/Resources/workers/"
python3 - "$app/Info.plist" <<'PY'
import plistlib,sys
from pathlib import Path
Path(sys.argv[1]).write_bytes(plistlib.dumps(dict(CFBundleName='小魔',CFBundleDisplayName='小魔',CFBundleExecutable='XiaoMo',CFBundleIdentifier='local.xiaomo.desktop-pet',CFBundlePackageType='APPL',CFBundleVersion='2',CFBundleShortVersionString='0.2',LSUIElement=True,NSHighResolutionCapable=True)))
PY
/usr/bin/codesign --force --sign - "$staging/小魔.app"
/usr/bin/codesign --verify --strict "$staging/小魔.app"
# Replace an existing build only after the complete new bundle is signed.
python3 - "$staging" "$out" <<'PY'
from pathlib import Path
import ctypes, os, sys
source=Path(sys.argv[1])/'小魔.app'
dest=Path(sys.argv[2])/'小魔.app'
if os.path.lexists(dest):
    # macOS RENAME_SWAP also allows upgrading the previous installation symlink.
    libc=ctypes.CDLL(None,use_errno=True)
    if libc.renamex_np(os.fsencode(source),os.fsencode(dest),2):
        err=ctypes.get_errno()
        raise OSError(err,os.strerror(err))
else:
    source.rename(dest)
PY
