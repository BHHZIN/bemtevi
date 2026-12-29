"""Win32 child routing, using synthetic HWND relationships on every platform."""
from types import SimpleNamespace

import pytest

from bemtevi.core import background


@pytest.mark.parametrize(("children", "expected"), [
    ([2, 3], 3),                # Toolbar nested inside a same-size panel.
    ([3, 2], 3),                # Enumeration order does not change the answer.
    ([2, 3, 4], 4),             # Multiple same-size wrappers.
    ([2, 5], 2),                # Preserve the first sibling when both overlap.
    ([5, 2, 3], 5),             # Do not descend through a covered sibling.
    ([2, 6, 7], 2),             # Hidden and disabled descendants stay ignored.
    ([2, 8], 2),                # An equal-area offset sibling is not a better match.
    ([2, 9, 3], 9),             # The smaller control retains precedence.
    ([10], 1),                  # A point outside every child targets the top level.
])
def test_same_size_descendant_wins_only_on_its_own_branch(monkeypatch, children, expected):
    import sys

    parents = {2: 1, 3: 2, 4: 3, 5: 1, 6: 2, 7: 2, 8: 1, 9: 1, 10: 1}
    bounds = {8: (-125, 12, -5, 42), 9: (-74, 19, -56, 28), 10: (5, 12, 125, 42)}

    def descendant(parent, child):
        while child in parents:
            child = parents[child]
            if child == parent:
                return True
        return False

    gui = SimpleNamespace(
        EnumChildWindows=lambda root, cb, acc: [cb(k, acc) for k in children],
        IsWindowEnabled=lambda h: h != 6,
        IsWindowVisible=lambda h: h != 7,
        GetWindowRect=lambda h: bounds.get(h, (-120, 12, 0, 42)),
        IsChild=descendant,
    )
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    assert background._deepest_child_at(1, -62, 25) == expected
