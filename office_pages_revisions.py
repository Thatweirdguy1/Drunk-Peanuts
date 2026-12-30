"""Native DOCX review markup for paragraph structure and formatting."""
from copy import deepcopy
from datetime import datetime, timezone
from difflib import SequenceMatcher
from itertools import count

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph
from PySide6.QtCore import Qt

from office_pages_comments import split_run

MARK_PATH = './w:pPr/w:rPr/w:ins | ./w:pPr/w:rPr/w:del'
TEXT_REVISIONS = {qn('w:ins'), qn('w:del')}


def stamp(node, author, next_id):
    node.set(qn('w:id'), str(next_id()))
    node.set(qn('w:author'), author)
    node.set(qn('w:date'), datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))


def format_snapshot(block):
    """Take a comparable snapshot of supported editor formatting."""
    fmt = block.blockFormat()
    alignment = fmt.alignment()
    paragraph = (
        WD_ALIGN_PARAGRAPH.CENTER if alignment & Qt.AlignHCenter else
        WD_ALIGN_PARAGRAPH.RIGHT if alignment & Qt.AlignRight else
        WD_ALIGN_PARAGRAPH.JUSTIFY if alignment & Qt.AlignJustify else WD_ALIGN_PARAGRAPH.LEFT,
        fmt.lineHeight() / 100 if fmt.lineHeightType() == 1 and fmt.lineHeight() else None,
    )
    spans = []
    start = 0
    iterator = block.begin()
    while not iterator.atEnd():
        fragment = iterator.fragment()
        if fragment.isValid():
            char = fragment.charFormat()
            end = start + len(fragment.text())
            color = char.foreground().color().name()[1:] if char.foreground().style() != Qt.NoBrush else None
            attributes = (char.fontWeight() >= 700, char.fontItalic(), char.fontUnderline(),
                          char.fontStrikeOut(), char.fontPointSize() or None, char.font().family() or None, color)
            if spans and spans[-1][2] == attributes:
                spans[-1] = (spans[-1][0], end, attributes)
            else:
                spans.append((start, end, attributes))
            start = end
        iterator += 1
    return paragraph, spans


def save_format(paragraph, original, edited, author, next_id, style=None):
    old_paragraph, old_spans = original
    new_paragraph, new_spans = edited
    if style or old_paragraph != new_paragraph:
        ppr = paragraph._p.get_or_add_pPr()
        previous = deepcopy(ppr)
        if style:
            paragraph.style = style
        if old_paragraph[0] != new_paragraph[0]:
            paragraph.alignment = new_paragraph[0]
        if old_paragraph[1] != new_paragraph[1]:
            paragraph.paragraph_format.line_spacing = new_paragraph[1]
        change = OxmlElement('w:pPrChange')
        stamp(change, author, next_id)
        change.append(previous)
        ppr.append(change)
    if old_spans == new_spans:
        return
    if any(node.tag not in (qn('w:pPr'), qn('w:r')) for node in paragraph._p) or any(
            child.tag not in (qn('w:rPr'), qn('w:t')) for run in paragraph.runs for child in run._r):
        raise ValueError('Tracked character formatting requires a plain text paragraph.')
    boundaries = sorted({edge for start, end, _ in old_spans + new_spans for edge in (start, end)})
    for edge in boundaries:
        split_run(paragraph, edge)
    start = 0
    for run in paragraph.runs:
        if not run.text:
            continue
        old = next(values for left, right, values in old_spans if left <= start < right)
        new = next(values for left, right, values in new_spans if left <= start < right)
        start += len(run.text)
        if old == new:
            continue
        rpr = run._r.get_or_add_rPr()
        previous = deepcopy(rpr)
        for key, prior, value in zip(('bold', 'italic', 'underline', 'strike', 'size', 'name', 'color'), old, new):
            if prior == value:
                continue
            if key == 'color':
                run.font.color.rgb = RGBColor.from_string(value) if value else None
            else:
                setattr(run.font, key, Pt(value) if key == 'size' and value else value)
        change = OxmlElement('w:rPrChange')
        stamp(change, author, next_id)
        change.append(previous)
        rpr.append(change)


def paragraph_revision(paragraph, kind, author, next_id):
    ppr = paragraph._p.get_or_add_pPr()
    if ppr.find(qn('w:sectPr')) is not None:
        raise ValueError('Move or remove the section boundary separately before tracking this paragraph.')
    if any(node.tag not in (qn('w:pPr'), qn('w:r')) for node in paragraph._p) or any(
            child.tag not in (qn('w:rPr'), qn('w:t')) for run in paragraph.runs for child in run._r):
        raise ValueError('Whole-paragraph revisions require plain text without anchors or embedded objects.')
    mark = ppr.find(qn('w:rPr'))
    if mark is None:
        mark = OxmlElement('w:rPr')
        ppr.insert_element_before(mark, 'w:sectPr', 'w:pPrChange')
    node = OxmlElement('w:' + kind)
    stamp(node, author, next_id)
    mark.append(node)
    if paragraph.runs:
        wrapper = OxmlElement('w:' + kind)
        stamp(wrapper, author, next_id)
        for run in paragraph.runs:
            if kind == 'del':
                for child in run._r.findall(qn('w:t')):
                    child.tag = qn('w:delText')
            wrapper.append(run._r)
        paragraph._p.append(wrapper)


def export_tracked_pages(pages, doc, blocks):
    from office_documents import _block
    from office_pages_native import STYLE, add_revision_text, revisions
    original = doc.paragraphs
    before = pages.original_paragraphs
    baseline = pages.tracked_formats
    if len(original) != len(before) or len(original) != len(baseline) or doc.tables or revisions(doc):
        raise ValueError('Save or resolve the existing Word changes before starting a new tracking session.')
    after = [block.text() for block in blocks]
    next_id = count(1).__next__
    author = pages.track_author

    def edit(paragraph, old_index, new_index):
        old_text, new_text = before[old_index], after[new_index]
        block = blocks[new_index]
        style = block.blockFormat().property(STYLE)
        old_format = baseline[old_index]
        new_format = format_snapshot(block)
        if old_text != new_text:
            if {props for _, _, props in old_format[1]} != {props for _, _, props in new_format[1]} and old_text and new_text:
                raise ValueError('Save text and character format changes to this paragraph in separate tracking sessions.')
            add_revision_text(paragraph, old_text, new_text, author, next_id)
            old_format = old_format[0], new_format[1]
        save_format(paragraph, old_format, new_format, author, next_id, style)

    for kind, i, j, k, l in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        old_count, new_count = j - i, l - k
        # Equal-length replacements are text edits. Structural changes are
        # represented as complete inserted and deleted paragraphs.
        if kind == 'equal' or kind == 'replace' and old_count == new_count:
            for offset in range(old_count):
                edit(original[i + offset], i + offset, k + offset)
            continue
        for paragraph in original[i:j]:
            paragraph_revision(paragraph, 'del', author, next_id)
        next_paragraph = original[j] if j < len(original) else None
        for block in blocks[k:l]:
            if block.textList():
                raise ValueError('Save list restructuring outside Track Changes.')
            fresh = next_paragraph.insert_paragraph_before() if next_paragraph is not None else doc.add_paragraph()
            _block(fresh, block, pages.editor.document())
            paragraph_revision(fresh, 'ins', author, next_id)


def review_items(doc, nodes):
    """Coalesce the run revisions belonging to one marked paragraph."""
    marks = {paragraph._p: mark for paragraph in doc.paragraphs for mark in paragraph._p.xpath(MARK_PATH)}
    return [node for node in nodes if not (
        node.tag in TEXT_REVISIONS and node.getparent() in marks)]


def resolve_extended_revision(node, accept):
    """Return whether this revision was resolved by the extended reviewer."""
    parent = node.getparent()
    if node.tag in (qn('w:pPrChange'), qn('w:rPrChange')):
        saved_tag = qn('w:pPr') if node.tag == qn('w:pPrChange') else qn('w:rPr')
        saved = node.find(saved_tag)
        if parent.tag != saved_tag or saved is None or len(node) != 1:
            raise ValueError('This format revision requires Word.')
        if accept:
            parent.remove(node)
        else:
            parent.getparent().replace(parent, deepcopy(saved))
        return True
    if node.tag not in TEXT_REVISIONS or parent.tag != qn('w:rPr') or parent.getparent().tag != qn('w:pPr'):
        return False
    paragraph = parent.getparent().getparent()
    if paragraph.tag != qn('w:p') or paragraph.getparent().tag != qn('w:body'):
        raise ValueError('This tracked paragraph belongs to a complex Word structure.')
    if any(child.tag not in (qn('w:pPr'), node.tag) for child in paragraph):
        raise ValueError('This Word paragraph has an independent content revision and requires Word.')
    if accept != (node.tag == qn('w:ins')):
        paragraph.getparent().remove(paragraph)
    else:
        from office_pages_native import resolve_revision
        for item in list(paragraph.findall(node.tag)):
            resolve_revision(item, accept)
        parent.remove(node)
        if not len(parent):
            parent.getparent().remove(parent)
    return True
