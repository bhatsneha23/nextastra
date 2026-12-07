from docx.oxml.ns import qn
from lxml.etree import _Element

from backend.app.analyzers.fonts import value


def _placeholder(instruction: str) -> str:
    """Display a field's command without its arguments or cached result."""
    command = instruction.strip().split(maxsplit=1)
    return "{" + (command[0].upper() if command else "FIELD") + "}"


def field_display(paragraph: _Element) -> tuple[str, bool]:
    """Read visible text and replace simple and complex fields with placeholders."""
    text: list[str] = []
    # Complex fields can nest; keep their instructions while ignoring cached display results.
    instructions: list[list[str]] = []
    contains_fields = False

    def visit(node: _Element) -> None:
        """Walk the story paragraph without descending into separate drawings."""
        nonlocal contains_fields
        if node.tag in {qn("w:drawing"), qn("w:pict"), qn("w:txbxContent")}:
            return
        if node.tag == qn("w:fldSimple"):
            contains_fields = True
            if not instructions:
                text.append(_placeholder(value(node, "w:instr") or ""))
            return
        if node.tag == qn("w:fldChar"):
            contains_fields = True
            marker = value(node, "w:fldCharType")
            if marker == "begin":
                instructions.append([])
            elif marker == "end" and instructions:
                instruction = "".join(instructions.pop())
                if not instructions:
                    text.append(_placeholder(instruction))
            return
        if node.tag == qn("w:instrText"):
            contains_fields = True
            if instructions:
                instructions[-1].append(node.text or "")
            return
        if not instructions:
            if node.tag == qn("w:t"):
                text.append(node.text or "")
            elif node.tag == qn("w:tab"):
                text.append("\t")
            elif node.tag in {qn("w:br"), qn("w:cr")}:
                text.append("\n")
        for item in node:
            visit(item)

    visit(paragraph)
    if instructions:
        text.append(_placeholder("".join(instructions[0])))
    return "".join(text), contains_fields
