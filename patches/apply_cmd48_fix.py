#!/usr/bin/env python3
"""
Apply the CMD48 fix to the kernel source in a robust way.

Replaces the whole sd_read_ext_regs() function body with a no-op so the
kernel never sends CMD48 to read SD extension registers. This fixes
MT7621/MT76x8 mtk-sd DMA timeout:

  msdc0 -> XXX CMD<48> wait xfer_done<512> timeout!!
  mmc0: error -145 reading general info of SD ext reg
  mmc0: error -145 whilst initialising SD card

Works on Linux 6.6 - 6.18 (any kernel that has sd_read_ext_regs()).

Usage:
    python3 apply_cmd48_fix.py /path/to/openwrt

The script searches recursively for drivers/mmc/core/sd.c and patches
all copies it finds (there is usually one active kernel tree).
"""
import sys
import os
import re

MARKER = "CMD48 fix for MT7621"

NEW_FUNC = """static int sd_read_ext_regs(struct mmc_card *card)
{
	/* CMD48 fix for MT7621/MT76x8 mtk-sd:
	 * The DMA engine cannot complete the 512-byte CMD48 read used by
	 * the SD extension register probe, aborting card initialization.
	 * Extension registers are optional; skip the probe entirely.
	 */
	return 0;
}
"""


def patch_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    if MARKER in content:
        print(f"SKIP (already patched): {path}")
        return None  # already patched counts as OK, not a failure

    # Locate the function. Match from its signature to the closing brace
    # at column 0 (kernel style: function closing brace starts at column 0).
    m = re.search(
        r'^static int sd_read_ext_regs\(struct mmc_card \*card\)\n\{',
        content, re.MULTILINE)
    if not m:
        print(f"WARN: sd_read_ext_regs() not found in {path}")
        return False

    start = m.start()
    # Find the next line that is exactly '}' at column 0
    end_match = re.search(r'^\}$', content[m.end():], re.MULTILINE)
    if not end_match:
        print(f"ERROR: closing brace not found in {path}")
        return False
    end = m.end() + end_match.end()

    content = content[:start] + NEW_FUNC + content[end:]

    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"PATCHED: {path}")
    return True


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 apply_cmd48_fix.py /path/to/openwrt")
        sys.exit(1)

    root = sys.argv[1]
    candidates = []
    for dirpath, dirnames, filenames in os.walk(root):
        norm = dirpath.replace('\\', '/')
        if 'sd.c' in filenames and norm.endswith('drivers/mmc/core'):
            candidates.append(os.path.join(dirpath, 'sd.c'))

    if not candidates:
        print("ERROR: no drivers/mmc/core/sd.c found. "
              "Run 'make target/linux/prepare' first.")
        sys.exit(1)

    results = [patch_file(p) for p in candidates]
    changed = sum(1 for r in results if r is True)
    already = sum(1 for r in results if r is None)
    failed = sum(1 for r in results if r is False)
    if failed and not changed and not already:
        print("ERROR: failed to patch any sd.c file")
        sys.exit(1)
    print(f"Done. Patched {changed} file(s), already OK {already}, failed {failed}.")


if __name__ == '__main__':
    main()
