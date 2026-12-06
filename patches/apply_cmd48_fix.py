#!/usr/bin/env python3
"""
Apply two SD-card fixes to drivers/mmc/core/sd.c in a robust way.

FIX 1 - CMD48 timeout (card not detected):
  Replaces sd_read_ext_regs() body with a no-op so the kernel never sends
  CMD48 to read SD extension registers. Fixes MT7621/MT76x8 mtk-sd DMA
  timeout:
    msdc0 -> XXX CMD<48> wait xfer_done<512> timeout!!
    mmc0: error -145 whilst initialising SD card

FIX 2 - force default speed 25MHz (card detected but writes corrupt):
  The MT7621 mtk-sd driver's runtime write tuning (TUNE_BWRITE) is broken
  at 50MHz high-speed on some cards (FORESEE industrial SD). Lowering the
  device-tree max-frequency to 25MHz is NOT enough: mmc_sd_init_card()
  calls mmc_sd_switch_hs() and then sets the clock from the card's high-
  speed capability (50MHz), overriding the device-tree limit.
  We stop the card from switching to high-speed so it stays in default
  speed (25MHz), where mtk-sd uses its static/conservative tuning branch.
  This is done by making mmc_sd_switch_hs() return 0 immediately.

Works on Linux 6.6 - 6.18.

Usage:
    python3 apply_cmd48_fix.py /path/to/openwrt

The script searches recursively for drivers/mmc/core/sd.c and patches
all copies it finds (there is usually one active kernel tree). Idempotent.
"""
import sys
import os
import re

MARKER = "CMD48 fix for MT7621"
HS_MARKER = "MT7621 force default speed"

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

# FIX 2: force the card to stay in default speed (25MHz).
# v6.12 signature is: int mmc_sd_switch_hs(struct mmc_card *card)
# (older kernels used "static int"). Returning 0 means "not high-speed",
# so mmc_sd_init_card() never calls mmc_set_timing(MMC_TIMING_SD_HS) and
# mmc_sd_get_max_clock() stays at the card's default 25MHz ceiling.
NEW_HS_FUNC = """int mmc_sd_switch_hs(struct mmc_card *card)
{
	/* MT7621 force default speed:
	 * mtk-sd write tuning (TUNE_BWRITE) is unreliable at 50MHz HS on
	 * this industrial SD card. Do not switch to high-speed, so the card
	 * remains at default speed 25MHz and uses the static tuning branch.
	 */
	return 0;
}
"""


def patch_sd_read_ext_regs(content):
    """FIX 1: no-op sd_read_ext_regs(). Returns (content, status)."""
    if MARKER in content:
        return content, None  # already patched

    m = re.search(
        r'^(?:static\s+)?int\s+sd_read_ext_regs\(\s*struct\s+mmc_card\s*\*card\s*\)\s*\n\{',
        content, re.MULTILINE)
    if not m:
        return content, False

    end_match = re.search(r'^\}$', content[m.end():], re.MULTILINE)
    if not end_match:
        return content, False
    end = m.end() + end_match.end()

    content = content[:m.start()] + NEW_FUNC + content[end:]
    print("  CMD48 fix applied (sd_read_ext_regs no-op)")
    return content, True


def patch_high_speed(content):
    """FIX 2: no-op mmc_sd_switch_hs(). Returns (content, status)."""
    if HS_MARKER in content:
        return content, None  # already patched

    # Match both "int mmc_sd_switch_hs(...)" and "static int ..."
    m = re.search(
        r'^(?:static\s+)?int\s+mmc_sd_switch_hs\(\s*struct\s+mmc_card\s*\*card\s*\)\s*\n\{',
        content, re.MULTILINE)
    if not m:
        return content, False

    end_match = re.search(r'^\}$', content[m.end():], re.MULTILINE)
    if not end_match:
        return content, False
    end = m.end() + end_match.end()

    content = content[:m.start()] + NEW_HS_FUNC + content[end:]
    print("  default-speed fix applied (mmc_sd_switch_hs no-op)")
    return content, True


def patch_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        original = f.read()

    content = original
    r1, r2 = None, None

    print(f"Patching {path}")
    content, r1 = patch_sd_read_ext_regs(content)
    content, r2 = patch_high_speed(content)

    # A result of False means the target function was not found at all.
    if r1 is False:
        print("  WARN: sd_read_ext_regs() not found")
    if r2 is False:
        print("  WARN: mmc_sd_switch_hs() not found")

    # Write back only if something changed.
    if content != original:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"  -> written: {path}")

    changed = (r1 is True or r2 is True)
    already = (r1 is None and r2 is None)
    # Success if at least one function got patched, or both were already done.
    # Failure only if BOTH functions were missing (completely wrong file).
    if changed:
        return True
    if already:
        return None
    # Only one missing is still acceptable (kernel version may lack one):
    # treat as OK if the other is already patched or was just patched.
    if (r1 is False and r2 is None) or (r2 is False and r1 is None):
        return None
    return False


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
