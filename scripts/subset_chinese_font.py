"""Make the Workbench's Chinese font from Noto Sans SC's own variable file.

`python scripts/subset_chinese_font.py NotoSansSC.ttf` writes
`assets/fonts/noto-sans-sc.woff2`: the 3,755 characters of GB2312's first level and the Chinese
punctuation, in the weights the Workbench draws, 400 to 600. A character outside them is drawn by
the machine's own face. The source is Google Fonts' `ofl/notosanssc/NotoSansSC[wght].ttf`, under
the SIL Open Font License (`assets/fonts/OFL-NotoSansSC.txt`); its digest is held below, so
another file is refused. It needs fontTools and brotli, which the product does not:
`uv run --no-project --with fonttools --with brotli python scripts/subset_chinese_font.py FILE`.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib import import_module
from io import BytesIO
from pathlib import Path

SOURCE_SHA256 = "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"
OUT = (
    Path(__file__).resolve().parents[1]
    / "src/alphalattice/interface/local_application/assets/fonts/noto-sans-sc.woff2"
)
WEIGHTS = (400, 600)
FIRST_LEVEL = (range(0xB0, 0xD8), range(0xA1, 0xFF))
"""GB2312's rows 16 to 55, its characters in common use, in the bytes of EUC-CN."""
PUNCTUATION = (
    range(0x3001, 0x3003),
    range(0x3007, 0x3012),
    range(0x3014, 0x3018),
    range(0xFF01, 0xFF02),
    range(0xFF05, 0xFF06),
    range(0xFF08, 0xFF0A),
    range(0xFF0B, 0xFF10),
    range(0xFF1A, 0xFF1C),
    range(0xFF1D, 0xFF1E),
    range(0xFF1F, 0xFF20),
    range(0xFF5E, 0xFF5F),
    range(0xFFE5, 0xFFE6),
)
"""Chinese punctuation and the full-width signs beside it. Quotation marks, dashes and the ellipsis
are drawn by Inter."""


def characters() -> str:
    """Every character the font holds."""
    # row 55 ends five places early, which decode to nothing
    level = (
        bytes((high, low)).decode("gb2312", "ignore")
        for high in FIRST_LEVEL[0]
        for low in FIRST_LEVEL[1]
    )
    return "".join(level) + "".join(chr(point) for row in PUNCTUATION for point in row)


def main(source: Path) -> None:
    """Write the font from its source, or refuse a file that is not that source."""
    subset, reader, instancer = map(  # fontTools is not the product's: only this script needs it
        import_module, ("fontTools.subset", "fontTools.ttLib", "fontTools.varLib.instancer")
    )
    held = source.read_bytes()
    digest = hashlib.sha256(held).hexdigest()
    if digest != SOURCE_SHA256:
        raise SystemExit(f"{source} is not the font this subset is made from: {digest}")
    font = instancer.instantiateVariableFont(
        reader.TTFont(BytesIO(held), recalcTimestamp=False), {"wght": WEIGHTS}
    )
    text = characters()
    options = subset.Options()
    options.layout_features = ["kern", "locl", "ccmp"]
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
    options.hinting = False
    chosen = subset.Subsetter(options)
    chosen.populate(text=text)
    chosen.subset(font)
    missing = {ord(c) for c in text} - set(font.getBestCmap())
    if missing:
        raise SystemExit(f"the source lacks {sorted(missing)}")
    font.flavor = "woff2"
    font.save(OUT, reorderTables=False)
    print(OUT.name, OUT.stat().st_size, "bytes,", len(text), "characters")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("source", type=Path, help="Noto Sans SC's variable font file")
    main(parser.parse_args().source)
