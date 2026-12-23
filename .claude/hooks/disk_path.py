"""A path in the spelling the disk has, for guard_edits.py.

macOS ignores case, so `Tests/x.py` and `tests/x.py` are one file, but the rules compare text. In
its own module because guard_edits.py reads stdin when it runs, so a test can't import it.
"""

import os
from pathlib import Path


def on_disk(path: Path) -> Path:
    """Absolute `path` with each part spelled as its folder lists it; a new part keeps its own.

    It doesn't ask whether the disk ignores case. On one that doesn't, `App/` beside `app/` is a
    slip, so the guard treats it as `app/` too.
    """
    real = Path(path.anchor)
    for part in path.parts[1:]:
        try:
            names = os.listdir(real)
        except OSError:  # not there yet, or not readable
            names = []
        if part not in names:
            folded = part.casefold()
            part = next((name for name in names if name.casefold() == folded), part)
        real /= part
    return real
