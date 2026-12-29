"""Guard document changes without reading cell contents or activating a window."""

from __future__ import annotations

from .types import ElementInfo, WindowInfo


def is_calc(window: WindowInfo | None) -> bool:
    return bool(window and window.class_name == "SALFRAME" and window.title.casefold().endswith(" calc"))


def calc_location(elements: list[ElementInfo]) -> str | None:
    """Read only the accessible name of Calc's name box inside the formula toolbar.

    None means the provider didn't expose this control. An empty string is a
    real, unsafe state, e.g. another workbook is still collecting references.
    Named ranges and localized formula names can also appear here.
    """
    bars = [
        el.rect for el in elements
        if el.role == "ToolBarControl" and "formul" in el.name.casefold().replace("ó", "o")
    ]
    for el in elements:
        if el.role != "ComboBoxControl" or el.password:
            continue
        x, y = el.center
        if any(l <= x < r and t <= y < b for l, t, r, b in bars):
            return el.name.strip()
    return None


def check_location(expected: str | None, live: str | None) -> None:
    if live == "":
        raise RuntimeError(
            "Calc sem endereço ativo. Conclua a edição na planilha anterior e observe novamente."
        )
    if expected is not None and live != expected:
        raise RuntimeError("A seleção do Calc mudou. Observe novamente antes de agir.")


def document_title(window: WindowInfo, *, managed_blender=False) -> str:
    """Normalize only Blender's dirty-file marker on a verified managed route."""
    if managed_blender and window.class_name == "GHOST_WindowClass":
        return window.title.removeprefix("* ")
    return window.title


def document_context(obs, *, managed_blender=False):
    window = obs.foreground
    if not window:
        return None
    location = calc_location(obs.elements) if is_calc(window) else None
    return window.hwnd, window.process, window.class_name, document_title(window, managed_blender=managed_blender), window.rect, location
