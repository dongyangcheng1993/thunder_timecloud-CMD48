#!/usr/bin/env python3
"""
Lower the MT7621 SD controller clock from 50 MHz to 25 MHz.

Fix: the MediaTek mtk-sd driver's runtime write-tuning (TUNE_BWRITE) is
unstable at 50 MHz on some cards (e.g. FORESEE industrial SD).  At 25 MHz
the driver switches to its static/conservative parameter branch and the
dynamic tuning loop is no longer needed, so writes become reliable.

What it changes:
    target/linux/ramips/dts/mt7621.dtsi
        max-frequency = <50000000>;   ->   max-frequency = <25000000>;

This value appears exactly once in mt7621.dtsi (the mmc@1e130000 node),
so it is safe to replace globally within that file.

The script searches recursively for mt7621.dtsi under the given root,
which covers both the source tree (target/linux/ramips/dts/) and any
copy under build_dir.  It is idempotent: already-patched files are OK.

Usage:
    python3 apply_sd_downclock.py /path/to/openwrt
"""
import sys
import os

OLD = "max-frequency = <50000000>;"
NEW = "max-frequency = <25000000>;"
MARKER = "max-frequency = <25000000>;"


def patch_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    if MARKER in content and OLD not in content:
        print(f"SKIP (already downclocked): {path}")
        return None  # already patched counts as OK

    count = content.count(OLD)
    if count == 0:
        print(f"WARN: {OLD!r} not found in {path}")
        return False

    content = content.replace(OLD, NEW)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"PATCHED: {path} (replaced {count} occurrence(s))")
    return True


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 apply_sd_downclock.py /path/to/openwrt")
        sys.exit(1)

    root = sys.argv[1]
    candidates = []
    for dirpath, dirnames, filenames in os.walk(root):
        if 'mt7621.dtsi' in filenames:
            candidates.append(os.path.join(dirpath, 'mt7621.dtsi'))

    if not candidates:
        print("ERROR: no mt7621.dtsi found under " + root)
        sys.exit(1)

    results = [patch_file(p) for p in candidates]
    changed = sum(1 for r in results if r is True)
    already = sum(1 for r in results if r is None)
    failed = sum(1 for r in results if r is False)
    if failed and not changed and not already:
        print("ERROR: failed to patch any mt7621.dtsi")
        sys.exit(1)
    print(f"Done. Patched {changed} file(s), already OK {already}, failed {failed}.")


if __name__ == '__main__':
    main()
