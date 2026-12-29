"""Fountain screenplay parsing and local exports."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph


SCENE = re.compile(r"^(?:INT|EXT|EST|INT\.?/EXT|I/E)(?:\.|\s)", re.I)
TITLE_KEYS = {"title", "credit", "author", "authors", "source", "draft date", "contact"}
TYPES = {"scene": "Scene Heading", "action": "Action", "character": "Character",
         "dialogue": "Dialogue", "parenthetical": "Parenthetical", "transition": "Transition",
         "shot": "Shot", "general": "General"}


@dataclass
class Element:
    kind: str
    text: str
    line: int
    dual: bool = False


def parse_fountain(source: str, mode: str = 'Screenplay') -> tuple[dict[str, str], list[Element]]:
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title: dict[str, str] = {}
    start = 0
    while start < len(lines):
        match = re.match(r"^([A-Za-z ]+):\s*(.*)$", lines[start])
        if not match or match.group(1).lower() not in TITLE_KEYS:
            break
        key = match.group(1).lower()
        value = match.group(2)
        start += 1
        while start < len(lines) and (lines[start].startswith("   ") or lines[start].startswith("\t")):
            value += "\n" + lines[start].strip()
            start += 1
        title[key] = value
    if title and start < len(lines) and not lines[start].strip():
        start += 1

    elements: list[Element] = []
    if mode == 'General':
        return {}, [Element('general', line, index) for index, line in enumerate(lines)]
    previous = ""
    boneyard = False
    for index in range(start, len(lines)):
        raw = lines[index]
        stripped = raw.strip()
        if "/*" in stripped:
            boneyard = True
        if boneyard:
            if "*/" in stripped:
                boneyard = False
            continue
        if not stripped:
            previous = ""
            continue
        if stripped.startswith("#"):
            elements.append(Element("section", stripped.lstrip("# "), index))
            previous = ""
            continue
        if stripped.startswith("="):
            kind = "pagebreak" if re.fullmatch(r"={3,}", stripped) else "synopsis"
            elements.append(Element(kind, stripped.lstrip("= "), index))
            previous = ""
            continue
        if stripped.startswith("[[") and stripped.endswith("]]"):
            elements.append(Element("note", stripped[2:-2], index))
            previous = ""
            continue
        forced = re.search(r'\[\[DP element: (shot|dialogue|general|parenthetical)\]\]$', stripped)
        text = re.sub(r"\[\[.*?\]\]", "", stripped).strip()
        if not text:
            continue
        dual = text.endswith("^")
        if dual:
            text = text[:-1].rstrip()
        if forced:
            kind = forced.group(1)
        elif mode == 'Theatre' and re.match(r'^(ACT|SCENE)\s+\S', text, re.I):
            kind = 'scene'
        elif mode == 'Theatre' and text.startswith('(') and text.endswith(')'):
            kind = 'parenthetical'
        elif text.startswith(".") and not text.startswith(".."):
            kind, text = "scene", text[1:]
        elif SCENE.match(text):
            kind = "scene"
        elif text.startswith(">") and text.endswith("<"):
            kind, text = "centered", text[1:-1].strip()
        elif text.startswith(">") or text.upper().endswith("TO:"):
            kind, text = "transition", text.lstrip("> ")
        elif text.startswith("!"):
            kind, text = "action", text[1:]
        elif text.startswith("~"):
            kind, text = "lyric", text[1:]
        elif text.startswith("@"):
            kind, text = "character", text[1:]
        elif (previous in {"character", "dialogue", "parenthetical"} and
              text.startswith("(") and text.endswith(")")):
            kind = "parenthetical"
        elif previous in {"character", "dialogue", "parenthetical"}:
            kind = "dialogue"
        elif (text == text.upper() and any(char.isalpha() for char in text) and
              len(text) <= 40 and index + 1 < len(lines) and lines[index + 1].strip()):
            kind = "character"
        else:
            kind = "action"
        elements.append(Element(kind, text, index, dual))
        previous = kind
    return title, elements


def plain_text(source: str) -> str:
    title, elements = parse_fountain(source)
    lines = [title.get("title", ""), title.get("credit", ""), title.get("author", "")]
    lines.extend(_strip_markup(element.text) for element in elements if element.kind not in {"section", "synopsis", "note"})
    return "\n\n".join(line for line in lines if line) + "\n"


def _runs(text: str):
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|_[^_]+_)", text):
        if part.startswith("**") and part.endswith("**"):
            yield "Bold", part[2:-2]
        elif part.startswith("*") and part.endswith("*"):
            yield "Italic", part[1:-1]
        elif part.startswith("_") and part.endswith("_"):
            yield "Underline", part[1:-1]
        elif part:
            yield "", part


def _strip_markup(text: str) -> str:
    return "".join(value for _, value in _runs(text))


def _inline_html(text: str) -> str:
    tags = {"Bold": "b", "Italic": "i", "Underline": "u"}
    return "".join(f"<{tags[style]}>{html.escape(value)}</{tags[style]}>" if style else html.escape(value)
                   for style, value in _runs(text))


def _layout(elements: list[Element]):
    """Pair a second caret-marked speech with the preceding speech."""
    index = 0
    while index < len(elements):
        current = elements[index]
        if current.kind != "character":
            yield current
            index += 1
            continue
        end = index + 1
        while end < len(elements) and elements[end].kind in {"dialogue", "parenthetical"}:
            end += 1
        if end < len(elements) and elements[end].kind == "character" and elements[end].dual:
            other_end = end + 1
            while other_end < len(elements) and elements[other_end].kind in {"dialogue", "parenthetical"}:
                other_end += 1
            yield (elements[index:end], elements[end:other_end])
            index = other_end
        else:
            for element in elements[index:end]:
                yield element
            index = end


def to_fdx(source: str, mode: str = 'Screenplay', include_title: bool = True) -> str:
    title, elements = parse_fountain(source, mode)
    root = ET.Element("FinalDraft", DocumentType="Script", Template="No", Version="5")
    if title and include_title:
        page = ET.SubElement(root, "TitlePage")
        content = ET.SubElement(page, "Content")
        for key, value in title.items():
            paragraph = ET.SubElement(content, "Paragraph", Type="General")
            ET.SubElement(paragraph, "Text").text = f"{key.title()}: {value}"
    content = ET.SubElement(root, "Content")
    def add(parent, element):
        if element.kind in {"section", "synopsis", "note", "pagebreak"}:
            return
        text = element.text
        attrs = {"Type": TYPES.get(element.kind, "Action")}
        if element.kind == "scene" and (match := re.search(r"\s+#([\w.-]+)#$", text)):
            attrs["Number"] = match.group(1)
            text = text[:match.start()]
        paragraph = ET.SubElement(parent, "Paragraph", attrs)
        for style, value in _runs(text):
            attrs = {"Style": style} if style else {}
            ET.SubElement(paragraph, "Text", attrs).text = value

    start_page = False
    for item in _layout(elements):
        if not isinstance(item, tuple) and item.kind == "pagebreak":
            start_page = True
            continue
        count = len(content)
        if isinstance(item, tuple):
            dual = ET.SubElement(ET.SubElement(content, "Paragraph"), "DualDialogue")
            for speech in item:
                for element in speech:
                    add(dual, element)
        else:
            add(content, item)
        if start_page and len(content) > count:
            content[-1].set("StartsNewPage", "Yes")
            start_page = False
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def from_fdx(source: str) -> str:
    root = ET.fromstring(source)
    if root.tag != "FinalDraft":
        raise ValueError("This is not a Final Draft document.")
    lines = []
    for paragraph in root.findall("./TitlePage/Content/Paragraph"):
        value = "".join(paragraph.itertext()).strip()
        if (match := re.match(r"^([A-Za-z ]+):\s*(.*)$", value)) and match.group(1).lower() in TITLE_KEYS:
            lines.append(value)
    if lines:
        lines.append("")

    def append(paragraph, dual=False):
        kind = paragraph.get("Type", "Action")
        def formatted(node):
            value = ''.join(node.itertext())
            styles = node.get('Style','').split('+')
            for style, marker in (('Bold','**'), ('Italic','*'), ('Underline','_')):
                if style in styles: value = marker + value + marker
            return value
        text = ''.join(formatted(node) for node in paragraph.findall('Text')).strip()
        if not text:
            return
        if kind == "Scene Heading" and not SCENE.match(text):
            text = "." + text
        elif kind == "Character":
            text = "@" + text + (" ^" if dual else "")
        elif kind == "Transition" and not text.endswith("TO:"):
            text = ">" + text
        elif kind in ('Shot','General'):
            text += ' [[DP element: '+kind.lower()+']]'
        elif kind == "Action" and text == text.upper() and len(text) <= 40:
            text = "!" + text
        if kind == "Scene Heading" and paragraph.get("Number"):
            text += f" #{paragraph.get('Number')}#"
        if kind not in {"Dialogue", "Parenthetical"} and lines and lines[-1]:
            lines.append("")
        lines.append(text)

    for paragraph in root.findall("./Content/Paragraph"):
        if paragraph.get("StartsNewPage") == "Yes":
            lines.extend(("", "===", ""))
        dual = paragraph.find("DualDialogue")
        if dual is not None:
            characters = 0
            for child in dual.findall("Paragraph"):
                if child.get("Type") == "Character":
                    characters += 1
                append(child, dual=characters == 2 and child.get("Type") == "Character")
        else:
            append(paragraph)
    return "\n".join(lines).rstrip() + "\n"


def merge_fdx(original: bytes, before: str, after: str) -> bytes:
    """Change supported paragraph text while retaining unrelated FDX XML nodes."""
    if b"<!DOCTYPE" in original.upper():
        raise ValueError("FDX with a document type declaration cannot be merged safely.")
    old_title, old_elements = parse_fountain(before)
    new_title, new_elements = parse_fountain(after)
    hidden = {"section", "synopsis", "note"}
    if ([item.kind for item in old_elements if item.kind not in hidden] !=
            [item.kind for item in new_elements if item.kind not in hidden]):
        raise ValueError("Changed paragraph types or page breaks cannot be merged safely.")
    old_elements = [item for item in old_elements if item.kind not in hidden | {"pagebreak"}]
    new_elements = [item for item in new_elements if item.kind not in hidden | {"pagebreak"}]
    if (len(old_elements) != len(new_elements) or
            any((a.kind, a.dual) != (b.kind, b.dual) for a, b in zip(old_elements, new_elements)) or
            old_title.keys() != new_title.keys()):
        raise ValueError("Added, removed, or retyped elements cannot be merged without risking FDX metadata.")
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    root = ET.fromstring(original, parser=parser)
    if root.tag != "FinalDraft":
        raise ValueError("This is not a Final Draft document.")
    content = root.find("Content")
    if content is None:
        raise ValueError("FDX has no screenplay content.")
    paragraphs = []
    for paragraph in content.findall("Paragraph"):
        dual = paragraph.find("DualDialogue")
        paragraphs.extend(dual.findall("Paragraph") if dual is not None else [paragraph])
    paragraphs = [p for p in paragraphs if any((t.text or "").strip() for t in p.findall("Text"))]
    if len(paragraphs) != len(old_elements):
        raise ValueError("FDX paragraph structure cannot be mapped safely to this draft.")

    def replace_text(paragraph: ET.Element, value: str) -> None:
        nodes = paragraph.findall("Text")
        if len(nodes) != 1:
            raise ValueError("A changed paragraph has multiple styled text runs; its formatting cannot be preserved safely.")
        nodes[0].text = value

    for paragraph, old, new in zip(paragraphs, old_elements, new_elements):
        if old.text == new.text:
            continue
        value = _strip_markup(new.text)
        if new.kind == "scene" and (match := re.search(r"\s+#([\w.-]+)#$", value)):
            paragraph.set("Number", match.group(1))
            value = value[:match.start()]
        elif new.kind == "scene":
            paragraph.attrib.pop("Number", None)
        replace_text(paragraph, value)

    title_content = root.find("./TitlePage/Content")
    for key, old_value in old_title.items():
        if old_value == new_title[key]:
            continue
        if title_content is None:
            raise ValueError("FDX title page cannot be mapped safely to this draft.")
        matches = [p for p in title_content.findall("Paragraph")
                   if "".join(p.itertext()).strip().lower().startswith(key + ":")]
        if len(matches) != 1:
            raise ValueError(f"FDX title field {key} cannot be mapped safely.")
        replace_text(matches[0], f"{key.title()}: {new_title[key]}")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n"


def to_html(source: str, mode: str = 'Screenplay', include_title: bool = True) -> str:
    title, elements = parse_fountain(source, mode)
    body = []
    if title and include_title:
        body.append('<section class="title-page">')
        for key in ("title", "credit", "author", "source", "contact", "draft date"):
            if title.get(key):
                body.append(f'<p class="title-{key.replace(" ", "-")}">{html.escape(title[key])}</p>')
        body.append("</section>")
    def paragraph(element):
        return f'<p class="{element.kind}">{_inline_html(element.text)}</p>'

    for item in _layout(elements):
        if isinstance(item, tuple):
            body.append('<div class="dual"><div>' + "".join(map(paragraph, item[0])) +
                        '</div><div>' + "".join(map(paragraph, item[1])) + '</div></div>')
        elif item.kind == "pagebreak":
            body.append('<div style="break-before:page"></div>')
        elif item.kind not in {"section", "synopsis", "note"}:
            body.append(paragraph(item))
    return ("<!doctype html><html><head><meta charset=\"utf-8\"><title>Screenplay</title>"
            "<style>@page{size:letter;margin:1in 1in 1in 1.5in}body{font:12pt Courier New,Courier,monospace;max-width:6in;margin:1in auto}"
            "p{margin:0 0 1em;white-space:pre-wrap}.scene,.shot{text-transform:uppercase}.character{margin-left:2.2in;margin-bottom:0}"
            ".dialogue{margin-left:1in;margin-right:1in}.parenthetical{margin-left:1.6in;margin-bottom:0}"
            ".transition{text-align:right;text-transform:uppercase}.centered{text-align:center}.dual{display:flex;gap:.25in}"
            ".dual>div{width:50%}.dual .character,.dual .dialogue,.dual .parenthetical{margin-left:0;margin-right:0}"
            ".title-page{text-align:center;break-after:page;min-height:8in}"
            ".title-title{padding-top:2.7in;text-transform:uppercase}.title-contact{text-align:left;padding-top:2in}"
            + (".character{text-align:center;margin-left:0}.dialogue,.parenthetical{margin-left:0;margin-right:0}.parenthetical{font-style:italic}" if mode == 'Theatre' else "") +
            "</style></head><body>" + "\n".join(body) + "</body></html>")


def to_markdown(source: str) -> str:
    title, elements = parse_fountain(source)
    lines = [f"# {title['title']}", ""] if title.get("title") else []
    for element in elements:
        text = element.text
        if element.kind == "section":
            lines.append(f"## {text}")
        elif element.kind == "synopsis":
            lines.append(f"> {text}")
        elif element.kind == "scene":
            lines.append(f"### {text}")
        elif element.kind == "character":
            lines.append(f"**{text}**" + (" ↔" if element.dual else ""))
        elif element.kind == "parenthetical":
            lines.append(f"*{text}*")
        elif element.kind != "note":
            lines.append(text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def to_pdf(source: str, target, layout_fdx: bytes | None = None, page_lines: dict[int, int] | None = None, mode: str = 'Screenplay', page_numbers: bool = True, include_title: bool = True) -> int:
    title, elements = parse_fountain(source, mode)
    width, height = letter
    layout = None
    styles = {}
    header = dialogue_breaks = None
    if layout_fdx:
        root = ET.fromstring(layout_fdx)
        layout = root.find("PageLayout")
        styles = {node.get("Type"): node for node in root.findall("ElementSettings")}
        header = root.find("HeaderAndFooter")
        dialogue_breaks = root.find("MoresAndContinueds/DialogueBreaks")

    def number(value, default, minimum, maximum):
        try:
            result = float(value)
            return result if minimum <= result <= maximum else default
        except (ValueError, TypeError):
            return default

    if layout is not None:
        size = layout.find("PageSize")
        if size is not None:
            width = 72 * number(size.get("Width"), width / 72, 5, 20)
            height = 72 * number(size.get("Height"), height / 72, 5, 20)
    top_margin = number(layout.get("TopMargin") if layout is not None else None, 72, 18, 216)
    bottom_margin = number(layout.get("BottomMargin") if layout is not None else None, 72, 18, 216)
    if height - top_margin - bottom_margin < 72:
        top_margin = bottom_margin = 72
    top = height - top_margin
    leading_name = layout.get("DocumentLeading") if layout is not None else None
    leading = {"Loose": 13.2, "Tight": 11.1, "Very Tight": 10.1, "VeryTight": 10.1}.get(leading_name, 12)
    first_number = int(number(header.get("StartingPage") if header is not None else None, 1, 1, 9999))
    show_header = page_numbers and (header is None or header.get("HeaderVisible") != "No")
    header_margin = number(layout.get("HeaderMargin") if layout is not None else None, 36, 12, top_margin)
    more = "(MORE)" if dialogue_breaks is None else (
        dialogue_breaks.get("DialogueBottom", "(MORE)") if dialogue_breaks.get("BottomOfPage") != "No" else "")
    continued = "(CONT'D)" if dialogue_breaks is None else (
        dialogue_breaks.get("DialogueTop", "(CONT'D)") if dialogue_breaks.get("TopOfNext") != "No" else "")
    document = canvas.Canvas(str(target) if isinstance(target, Path) else target, pagesize=(width, height), pageCompression=1)
    document.setTitle(title.get("title", "Screenplay"))
    if title and include_title:
        document.setFont("Courier-Bold", 12)
        document.drawCentredString(width / 2, height * 0.65, title.get("title", "").upper())
        document.setFont("Courier", 12)
        for offset, key in enumerate(("credit", "author", "source")):
            if title.get(key):
                document.drawCentredString(width / 2, height * 0.59 - offset * 18, title[key])
        if title.get("contact"):
            document.drawString(108, 100, title["contact"].splitlines()[0])
        if title.get("draft date"):
            document.drawRightString(width - 72, 100, title["draft date"])
        document.showPage()
    page = 1
    y = top
    locations = {"scene": (108, 432), "shot": (108, 432), "action": (108, 432),
                 "character": (252, 280), "dialogue": (180, 252), "parenthetical": (216, 216),
                 "transition": (108, 432), "centered": (108, 432), "lyric": (180, 252),
                 "general": (108, 432)}
    if mode == 'Theatre':
        locations.update(character=(108,432), dialogue=(108,432), parenthetical=(108,432))
    elif mode == 'General':
        locations['general'] = (72,468)

    def draw_number():
        document.setFont("Courier", 12)
        document.drawRightString(width - 72, height - header_margin, f"{first_number + page - 1}.")

    if show_header and header is not None and header.get("HeaderFirstPage") == "Yes":
        draw_number()

    def new_page():
        nonlocal page, y
        document.showPage()
        page += 1
        y = top
        if show_header:
            draw_number()

    def block(element: Element, column_width: float | None = None):
        x, available = locations.get(element.kind, (108, 432))
        spec = styles.get(TYPES.get(element.kind))
        paragraph_spec = spec.find("ParagraphSpec") if spec is not None else None
        font_spec = spec.find("FontSpec") if spec is not None else None
        if paragraph_spec is not None:
            left = number(paragraph_spec.get("LeftIndent"), x / 72, 0.25, width / 72 - 1)
            right = number(paragraph_spec.get("RightIndent"), (x + available) / 72, left + .5, width / 72 - .25)
            x, available = left * 72, (right - left) * 72
        if column_width is not None:
            available = column_width
        size = number(font_spec.get("Size") if font_spec is not None else None, 12, 8, 18)
        spacing = number(paragraph_spec.get("Spacing") if paragraph_spec is not None else None, 1, .8, 3)
        alignment = paragraph_spec.get("Alignment") if paragraph_spec is not None else ""
        align = {"Left": 0, "Center": 1, "Centered": 1, "Right": 2, "Justified": 4, "Full": 4}.get(
            alignment, 2 if element.kind == "transition" else 1 if element.kind == "centered" else 0)
        if mode == 'Theatre' and element.kind == 'character': align = 1
        flags = font_spec.get("Style", "").split("+") if font_spec is not None else []
        bold, italic = "Bold" in flags, "Italic" in flags
        font = ("Courier-BoldOblique" if bold and italic else "Courier-Bold" if bold else
                "Courier-Oblique" if italic else "Courier")
        indent = number(paragraph_spec.get("FirstIndent") if paragraph_spec is not None else None, 0, -1, 1) * 72
        style = ParagraphStyle("script", fontName=font, fontSize=size, leading=size * spacing * leading / 12,
                               alignment=align, firstLineIndent=indent)
        value = element.text.upper() if "AllCaps" in flags else element.text
        content = html.escape(value) if mode == 'General' else _inline_html(value)
        if "Underline" in flags:
            content = f"<u>{content}</u>"
        paragraph = Paragraph(content or "&nbsp;", style)
        _, block_height = paragraph.wrap(available, height)
        before = number(paragraph_spec.get("SpaceBefore") if paragraph_spec is not None else None,
                        0 if element.kind in {"dialogue", "parenthetical"} else 12, 0, 72)
        starts_page = paragraph_spec is not None and paragraph_spec.get("StartsNewPage") == "Yes"
        return paragraph, block_height, before, x, available, starts_page

    def draw_block(element: Element, speaker: Element | None = None):
        nonlocal y

        def next_page():
            nonlocal y
            if speaker is not None and more and y - leading >= bottom_margin:
                document.setFont("Courier", 12)
                document.drawString(locations["character"][0], y - leading, more)
            new_page()
            if speaker is not None and continued:
                label, label_height, _, cue_x, _, _ = block(
                    Element("character", f"{speaker.text} {continued}", speaker.line))
                label.drawOn(document, cue_x, y - label_height)
                y -= label_height

        paragraph, block_height, before, x, available, starts_page = block(element)
        if starts_page and y < top:
            new_page()
        before = before if y < top else 0
        if y - before - min(block_height, 24) < bottom_margin:
            next_page()
            before = 0
        if page_lines is not None:
            page_lines[element.line] = page
        y -= before

        current = paragraph
        while True:
            _, current_height = current.wrap(available, height)
            room = y - bottom_margin
            if current_height <= room:
                current.drawOn(document, x, y - current_height)
                y -= current_height
                return
            reserve = leading if speaker is not None and more else 0
            parts = current.split(available, room - reserve) if room > reserve else []
            if len(parts) < 2:
                if y == top:
                    raise ValueError("A screenplay paragraph cannot fit on the selected page size.")
                next_page()
                continue
            fragment, current = parts
            _, fragment_height = fragment.wrap(available, height)
            fragment.drawOn(document, x, y - fragment_height)
            y -= fragment_height
            next_page()

    items = [item for item in _layout(elements) if isinstance(item, tuple) or item.kind not in {"section", "synopsis", "note"}]
    speaker = None
    for index, item in enumerate(items):
        if isinstance(item, tuple):
            speaker = None
            columns = [[block(element, 205) for element in speech] for speech in item]
            needed = max(sum(block_height + before for _, block_height, before, *_ in column) for column in columns)
            if needed > height - top_margin - bottom_margin:
                # ponytail: overlong dual speeches become sequential so no text is clipped.
                for speech in item:
                    for element in speech:
                        draw_block(element)
                continue
            if y - needed < bottom_margin:
                new_page()
            if page_lines is not None:
                for speech in item:
                    for element in speech:
                        page_lines[element.line] = page
            for x, column in zip((108, 333), columns):
                column_y = y
                for paragraph, block_height, before, *_ in column:
                    column_y -= before
                    paragraph.drawOn(document, x, column_y - block_height)
                    column_y -= block_height
            y -= needed
            continue
        if item.kind == "pagebreak":
            speaker = None
            if y < top and any(isinstance(piece, tuple) or piece.kind != "pagebreak" for piece in items[index + 1:]):
                new_page()
            if page_lines is not None:
                page_lines[item.line] = page
            continue
        if item.kind == "character":
            speaker = item
            speech = []
            for following in items[index + 1:]:
                if isinstance(following, tuple) or following.kind not in {"parenthetical", "dialogue"}:
                    break
                speech.append(block(following))
            if speech and y < top:
                _, cue_height, cue_before, *_ = block(item)
                total = cue_height + sum(part[1] + part[2] for part in speech)
                first = speech[0]
                minimum = cue_height + first[2] + min(first[1], first[0].style.leading * 2)
                if items[index + 1].kind == "parenthetical" and len(speech) > 1:
                    minimum = cue_height + first[1] + speech[1][2] + min(speech[1][1], speech[1][0].style.leading * 2)
                needed = total if total <= top - bottom_margin else minimum + (leading if more else 0)
                if y - cue_before - needed < bottom_margin:
                    new_page()
        elif item.kind not in {"dialogue", "parenthetical"}:
            speaker = None
            if item.kind == "scene" and y < top and index + 1 < len(items):
                following = items[index + 1]
                if not isinstance(following, tuple) and following.kind == "action":
                    _, heading_height, heading_before, *_ = block(item)
                    paragraph, action_height, action_before, *_ = block(following)
                    needed = heading_height + heading_before + action_before + min(action_height, paragraph.style.leading * 2)
                    if y - needed < bottom_margin:
                        new_page()
        draw_block(item, speaker if mode == "Screenplay" and item.kind in {"dialogue", "parenthetical"} else None)
    document.save()
    return page


EXPORTS = {".fountain": lambda text: text, ".fdx": to_fdx, ".txt": plain_text,
           ".html": to_html, ".md": to_markdown}


def export_script(source: str, target: Path, layout_fdx: bytes | None = None) -> None:
    if target.exists():
        raise FileExistsError(f"Output already exists: {target.name}")
    if target.suffix.lower() == ".pdf":
        to_pdf(source, target, layout_fdx)
    elif target.suffix.lower() in EXPORTS:
        target.write_text(EXPORTS[target.suffix.lower()](source), encoding="utf-8")
    else:
        raise ValueError("Choose PDF, Fountain, FDX, TXT, HTML, or Markdown.")
