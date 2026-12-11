from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from zipfile import BadZipFile

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.section import _Footer, _Header
from docx.shared import Length
from docx.styles.style import BaseStyle
from docx.table import Table
from docx.text.font import Font
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml.etree import XMLSyntaxError, _Element

from backend.app.analyzers.fields import field_display
from backend.app.analyzers.fonts import FontResolver, child, value
from backend.app.analyzers.pages import assign_approx_pages
from backend.app.handlers.base import ElementMap, InvalidDocxError
from backend.app.schemas.blueprint import (
    Blueprint,
    BodyElement,
    FontFormatting,
    ImageElement,
    ParagraphElement,
    RunInfo,
    SectionInfo,
    StoryInfo,
    StoryParagraph,
    StyleInfo,
    TableElement,
    TextboxElement,
)

PLACEMENTS = {qn("wp:inline"): "inline", qn("wp:anchor"): "floating"}


def _font_info(font: Font) -> FontFormatting:
    """Read direct font properties without guessing inherited values."""
    color = font.color
    if color.theme_color is not None:
        color_value = f"theme:{color.theme_color.name}"
    else:
        color_value = f"#{color.rgb}" if color.rgb is not None else None
    return FontFormatting(
        font=font.name,
        size_pt=_points(font.size),
        bold=font.bold,
        italic=font.italic,
        color=color_value,
    )


def _points(length: Length | None) -> float | None:
    """Return points for a Word length, if specified."""
    return length.pt if length is not None else None


HEADING_LEVELS = {f"Heading{level}": level for level in range(1, 10)}


class _DocxAnalysis:
    """Collect blueprint values, retaining the XML nodes behind their IDs."""

    def __init__(self, doc: WordDocument) -> None:
        """Index the supplied styles without synthesizing missing style parts."""
        self.doc = doc
        self.ids: ElementMap = {}
        self.counts: dict[str, int] = defaultdict(int)
        self.used_styles: dict[str, StyleInfo] = {}
        self.style_definitions: dict[str, BaseStyle] = {}
        self.default_styles: dict[str, str] = {}
        styles_element = None
        if RELATIONSHIP_TYPE.STYLES in (rel.reltype for rel in doc.part.rels.values()):
            styles = doc.styles
            styles_element = styles.element
            self.style_definitions = {style.style_id: style for style in styles}
            for kind in ("paragraph", "character", "table"):
                default = styles.default(WD_STYLE_TYPE[kind.upper()])
                if default is not None:
                    self.default_styles[kind] = default.style_id

        self.fonts = FontResolver(doc, styles_element)

    def _style_layers(self, style_id: str | None) -> Iterator[_Element | None]:
        """Yield properties of a style and its bases in precedence order."""
        visited: set[str] = set()
        while style_id and style_id not in visited:
            visited.add(style_id)
            style = self.style_definitions.get(style_id)
            if style is None:
                break
            yield child(style.element, "w:rPr")
            style_id = value(child(style.element, "w:basedOn"))

    def _remember(self, prefix: str, node: _Element) -> str:
        """Assign an ID and store the original element reference."""
        self.counts[prefix] += 1
        identifier = f"{prefix}_{self.counts[prefix]}"
        self.ids[identifier] = node
        return identifier

    def _record_style(self, node: _Element, property_path: str, kind: str) -> str | None:
        """Record a referenced style and its available base definitions."""
        reference = child(node, property_path)
        style_id = reference.get(qn("w:val")) if reference is not None else None
        style_id = style_id or self.default_styles.get(kind)
        current = style_id
        while current and current not in self.used_styles:
            style = self.style_definitions.get(current)
            if style is None:
                break
            base = style.base_style
            base_id = base.style_id if base is not None else None
            heading_level = HEADING_LEVELS.get(current) if style.builtin and style.type == WD_STYLE_TYPE.PARAGRAPH else None
            self.used_styles[current] = StyleInfo(
                id=current, name=style.name, kind=style.type.name.lower(), heading_level=heading_level,
                based_on=base_id, effective=self.fonts.resolve(self._style_layers(current)), **_font_info(style.font).model_dump(),
            )
            current = base_id
        return style_id

    def paragraph_runs(self, paragraph: Paragraph, style: str | None) -> list[RunInfo]:
        """Read runs in order, including runs inside hyperlinks."""
        runs = []
        for item in paragraph.iter_inner_content():
            for run in (item,) if isinstance(item, Run) else item.runs:
                run_style = self._record_style(run._element, "w:rPr/w:rStyle", "character")
                effective = self.fonts.resolve((
                    child(run._element, "w:rPr"),
                    *self._style_layers(run_style),
                    *self._style_layers(style),
                ))
                runs.append(RunInfo(
                    text=run.text,
                    style=run_style, effective=effective,
                    underline=bool(run.underline) if run.underline is not None else None,
                    **_font_info(run.font).model_dump(),
                ))
        return runs

    def _images(self, node: _Element, parent_id: str | None = None) -> list[ImageElement]:
        """Read inline and anchored picture drawings in XML order."""
        images = []
        for drawing in node.iter(*PLACEMENTS):
            if drawing.find(f".//{qn('pic:pic')}") is None:
                continue
            extent = drawing.find(qn("wp:extent"))
            images.append(ImageElement(
                id=self._remember("img", drawing),
                placement=PLACEMENTS[drawing.tag],
                width_emu=int(extent.get("cx")) if extent is not None and extent.get("cx") else None,
                height_emu=int(extent.get("cy")) if extent is not None and extent.get("cy") else None,
                parent_id=parent_id,
            ))
        return images

    def _textboxes(self, node: _Element, parent_id: str | None = None) -> list[TextboxElement]:
        """Find text-box stories within a body block or header/footer."""
        boxes = []
        for box in node.iter(qn("w:txbxContent")):
            text = "\n".join(
                field_display(paragraph)[0] for paragraph in box.iter(qn("w:p"))
                if next(paragraph.iterancestors(qn("w:txbxContent")), None) is box
            )
            boxes.append(TextboxElement(
                id=self._remember("textbox", box), text=text, parent_id=parent_id,
            ))
        return boxes

    def _story_text(self, node: _Element, parent: Table | _Header | _Footer) -> str:
        """Read descendant paragraphs and remember styles used in nested content."""
        for table in node.iter(qn("w:tbl")):
            self._record_style(table, "w:tblPr/w:tblStyle", "table")
        paragraphs = []
        for element in node.iter(qn("w:p")):
            paragraph = Paragraph(element, parent)
            if next(element.iterancestors(qn("w:txbxContent")), None) is not None:
                continue
            style = self._record_style(element, "w:pPr/w:pStyle", "paragraph")
            self.paragraph_runs(paragraph, style)
            paragraphs.append(paragraph.text)
        return "\n".join(paragraphs)

    def _table(self, node: _Element) -> TableElement:
        """Read the table grid and preserve row and column positions."""
        table = Table(node, self.doc)
        identifier = self._remember("t", node)
        style = self._record_style(node, "w:tblPr/w:tblStyle", "table")
        cell_text = []
        for row in table.rows:
            texts = [""] * row.grid_cols_before
            texts.extend(self._story_text(cell._element, table) for cell in row.cells)
            texts.extend([""] * row.grid_cols_after)
            cell_text.append(texts)
        return TableElement(
            id=identifier,
            style=style,
            rows=len(table.rows),
            cols=len(table.columns),
            cell_text=cell_text,
            text="\n".join("\t".join(row) for row in cell_text),
        )

    def _body_elements(self) -> list[BodyElement]:
        """Walk body children with paragraphs, tables and images interleaved."""
        elements: list[BodyElement] = []
        for node in self.doc.element.body:
            if node.tag == qn("w:p"):
                paragraph = Paragraph(node, self.doc)
                style = self._record_style(node, "w:pPr/w:pStyle", "paragraph")
                element = ParagraphElement(
                    id=self._remember("p", node),
                    style=style,
                    text=paragraph.text,
                    runs=self.paragraph_runs(paragraph, style),
                )
            elif node.tag == qn("w:tbl"):
                element = self._table(node)
            else:
                continue
            elements.append(element)
            elements.extend(self._images(node, element.id))
            elements.extend(self._textboxes(node, element.id))
        return elements

    def _story(
        self, story: _Header | _Footer, previous: StoryInfo | None, prefix: str,
    ) -> StoryInfo:
        """Reuse linked content and avoid creating definitions for absent stories."""
        if story.is_linked_to_previous:
            return StoryInfo(
                linked_to_previous=True,
                text=previous.text if previous else "",
                images=previous.images if previous else [],
                paragraphs=previous.paragraphs if previous else [],
                textboxes=previous.textboxes if previous else [],
            )
        paragraphs = []
        for node in story._element.iter(qn("w:p")):
            if next(node.iterancestors(qn("w:txbxContent")), None) is not None:
                continue
            paragraph = Paragraph(node, story)
            style = self._record_style(node, "w:pPr/w:pStyle", "paragraph")
            text, contains_fields = field_display(node)
            paragraphs.append(StoryParagraph(
                id=self._remember(prefix, node), style=style, text=text,
                runs=self.paragraph_runs(paragraph, style), contains_fields=contains_fields,
            ))
        for table in story._element.iter(qn("w:tbl")):
            self._record_style(table, "w:tblPr/w:tblStyle", "table")
        return StoryInfo(
            linked_to_previous=False,
            text="\n".join(paragraph.text for paragraph in paragraphs),
            paragraphs=paragraphs,
            textboxes=self._textboxes(story._element),
            images=self._images(story._element),
        )

    def _sections(self) -> list[SectionInfo]:
        """Read page setup and each section's header and footer variants."""
        sections: list[SectionInfo] = []
        headers: dict[str, StoryInfo] = {}
        footers: dict[str, StoryInfo] = {}
        for section in self.doc.sections:
            headers = {
                "default": self._story(section.header, headers.get("default"), "hdr"),
                "first": self._story(section.first_page_header, headers.get("first"), "hdr"),
                "even": self._story(section.even_page_header, headers.get("even"), "hdr"),
            }
            footers = {
                "default": self._story(section.footer, footers.get("default"), "ftr"),
                "first": self._story(section.first_page_footer, footers.get("first"), "ftr"),
                "even": self._story(section.even_page_footer, footers.get("even"), "ftr"),
            }
            columns_element = child(section._sectPr, "w:cols")
            columns = value(columns_element, "w:num")
            column_count = len(columns_element.findall(qn("w:col"))) if columns_element is not None else 0
            sections.append(SectionInfo(
                columns=int(columns) if columns else column_count or 1,
                page_width_pt=_points(section.page_width),
                page_height_pt=_points(section.page_height),
                top_margin_pt=_points(section.top_margin),
                right_margin_pt=_points(section.right_margin),
                bottom_margin_pt=_points(section.bottom_margin),
                left_margin_pt=_points(section.left_margin),
                orientation="landscape" if section.orientation == WD_ORIENT.LANDSCAPE else "portrait",
                headers=headers,
                footers=footers,
            ))
        return sections

    def blueprint(self) -> Blueprint:
        """Build the serializable blueprint for this document."""
        elements = self._body_elements()
        sections = self._sections()
        return Blueprint(elements=elements, sections=sections, styles=list(self.used_styles.values()))


def effective_run_colors(document: WordDocument, paragraph: Paragraph) -> list[str | None]:
    """Read current run colors using the same inheritance rules as the analyzer."""
    analysis = _DocxAnalysis(document)
    style = analysis._record_style(paragraph._element, "w:pPr/w:pStyle", "paragraph")
    return [run.effective.color for run in analysis.paragraph_runs(paragraph, style)]


def load_docx(path: str | Path) -> tuple[WordDocument, Blueprint, ElementMap]:
    """Load and inspect the same editable XML tree without rendering it."""
    source = Path(path)
    if source.suffix.lower() != ".docx":
        raise InvalidDocxError(f"Expected a .docx file: {source}")
    try:
        document = Document(str(source))
        if document.element.tag != qn("w:document") or document.element.body is None:
            raise ValueError("Missing Word document body")
        analysis = _DocxAnalysis(document)
        blueprint = analysis.blueprint()
    except (PackageNotFoundError, BadZipFile, XMLSyntaxError, OSError, KeyError,
            ValueError, AttributeError) as exc:
        raise InvalidDocxError(f"Cannot read DOCX file: {source}") from exc
    return document, blueprint, analysis.ids


def analyze_docx(path: str | Path) -> tuple[Blueprint, ElementMap]:
    """Inspect a DOCX without changing it and return its blueprint and XML map."""
    _, blueprint, ids = load_docx(path)
    assign_approx_pages(Path(path), blueprint)
    return blueprint, ids
