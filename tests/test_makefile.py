"""`make -C <dir>` works on <dir>: recipes mount $(CURDIR), not $(PWD).

Under `make -C`, $(PWD) is still the caller's folder, so the container would test the wrong tree.
"""

import re
from pathlib import Path

import pytest

MAKEFILE = Path(__file__).resolve().parent.parent / "Makefile"


def test_recipes_use_the_folder_make_runs_in():
    if not MAKEFILE.exists():
        pytest.skip("no Makefile here (the mutation image)")
    lines = MAKEFILE.read_text().splitlines()
    wrong = [f"{n}: {line.strip()}" for n, line in enumerate(lines, 1) if _uses_pwd(line)]
    assert not wrong, "Use $(CURDIR) instead of $(PWD) in the Makefile:\n" + "\n".join(wrong)


def _uses_pwd(line: str) -> bool:
    # $$PWD and $${PWD} are fine: the recipe's shell expands them, in the folder make runs in.
    return re.search(r"(?<!\$)\$[({]PWD[)}]", line) is not None
