from collections.abc import Iterable

from docx.document import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml.ns import qn
from lxml.etree import _Element, fromstring

from backend.app.schemas.blueprint import FontFormatting

THEME_COLORS = {
    "dark1": "dk1", "light1": "lt1", "dark2": "dk2", "light2": "lt2",
    "text1": "dk1", "background1": "lt1", "text2": "dk2", "background2": "lt2",
    "hyperlink": "hlink", "followedHyperlink": "folHlink",
}


def child(node: _Element | None, path: str) -> _Element | None:
    """Look up a namespaced XML child path."""
    return node.find("/".join(qn(tag) for tag in path.split("/"))) if node is not None else None


def value(node: _Element | None, name: str = "w:val") -> str | None:
    """Read a qualified XML attribute if present."""
    return node.get(qn(name)) if node is not None else None


def _toggle(node: _Element | None) -> bool | None:
    """Interpret a Word on/off value."""
    return None if node is None else value(node) not in {"0", "false", "off"}


class FontResolver:
    """Resolve effective run properties from Word's formatting layers."""

    def __init__(self, document: Document, styles: _Element | None) -> None:
        """Read document defaults and the related theme."""
        self.defaults = child(styles, "w:docDefaults/w:rPrDefault/w:rPr")
        theme = next(
            (rel.target_part.blob for rel in document.part.rels.values()
             if rel.reltype == RELATIONSHIP_TYPE.THEME and not rel.is_external),
            None,
        )
        self.theme = fromstring(theme) if theme else None

    def _family(self, token: str) -> str | None:
        """Find the theme typeface for a major or minor font token."""
        family = "majorFont" if token.startswith("major") else "minorFont"
        script = {"EastAsia": "ea", "Bidi": "cs"}.get(token[5:], "latin")
        item = child(self.theme, f"a:themeElements/a:fontScheme/a:{family}/a:{script}")
        if item is not None and item.get("typeface"):
            return item.get("typeface")
        latin = child(self.theme, f"a:themeElements/a:fontScheme/a:{family}/a:latin")
        return latin.get("typeface") if latin is not None else None

    def _color(self, node: _Element | None) -> str | None:
        """Resolve theme or RGB color and apply optional shade or tint."""
        token = value(node, "w:themeColor")
        if token:
            name = THEME_COLORS.get(token, token)
            slot = child(self.theme, f"a:themeElements/a:clrScheme/a:{name}")
            if slot is not None and len(slot):
                rgb = slot[0].get("lastClr") or slot[0].get("val")
                if rgb and len(rgb) == 6:
                    shade = value(node, "w:themeShade")
                    tint = value(node, "w:themeTint")
                    channels = [int(rgb[i:i + 2], 16) for i in (0, 2, 4)]
                    if shade:
                        channels = [round(channel * int(shade, 16) / 255) for channel in channels]
                    if tint:
                        channels = [round(255 - (255 - channel) * int(tint, 16) / 255)
                                    for channel in channels]
                    return "#" + "".join(f"{channel:02X}" for channel in channels)
        rgb = value(node)
        if rgb == "auto":
            return "auto"
        return f"#{rgb.upper()}" if rgb else None

    def resolve(self, layers: Iterable[_Element | None]) -> FontFormatting:
        """Take the first specified value for each independent font property."""
        result = FontFormatting()
        for properties in (*layers, self.defaults):
            if properties is None:
                continue
            if result.font is None:
                fonts = child(properties, "w:rFonts")
                for name, theme in (("ascii", "asciiTheme"), ("hAnsi", "hAnsiTheme"),
                                    ("eastAsia", "eastAsiaTheme"), ("cs", "cstheme")):
                    token = value(fonts, f"w:{theme}")
                    result.font = (self._family(token) if token else None) or value(fonts, f"w:{name}")
                    if result.font:
                        break
            if result.size_pt is None:
                size = value(child(properties, "w:sz"))
                result.size_pt = int(size) / 2 if size is not None else None
            if result.bold is None:
                result.bold = _toggle(child(properties, "w:b"))
            if result.italic is None:
                result.italic = _toggle(child(properties, "w:i"))
            if result.color is None:
                result.color = self._color(child(properties, "w:color"))
        if result.font is None:
            result.font = self._family("minorHAnsi")
        if result.bold is None:
            result.bold = False
        if result.italic is None:
            result.italic = False
        if result.color is None:
            result.color = "auto"
        return result
