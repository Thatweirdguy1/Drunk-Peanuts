"""Live, editable page guides for the Pages text canvas."""
from PySide6.QtCore import QPoint, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QTextEdit


class PagesEditor(QTextEdit):
    """Keep the real text document editable while Qt lays it out in pages."""

    def __init__(self):
        super().__init__()
        self.paper = None
        self.page_width = 0.0
        self.page_height = 0.0
        self.page_margin = 0.0
        self.default_margin = 56.0
        self.repaginate = QTimer(self)
        self.repaginate.setSingleShot(True)
        self.repaginate.timeout.connect(self._layout_pages)
        self.textChanged.connect(self._schedule_pagination)
        self.document().documentLayout().documentSizeChanged.connect(self._document_resized)

    def _schedule_pagination(self):
        if self.paper is not None:
            self.repaginate.start(0)

    def _document_resized(self, _size):
        if self.document().pageSize().height() < 0:
            self._schedule_pagination()
        self.viewport().update()

    def set_pagination(self, paper):
        """Set page geometry in points, or restore continuous editing."""
        self.paper = paper
        if paper is None:
            self.repaginate.stop()
            self.setLineWrapMode(QTextEdit.WidgetWidth)
            self.document().setDocumentMargin(self.default_margin)
            self.document().setPageSize(QSizeF(self.viewport().width(), -1))
        else:
            self.setLineWrapMode(QTextEdit.FixedPixelWidth)
            self._layout_pages()
        self.viewport().update()

    def _layout_pages(self):
        if self.paper is None:
            return
        width, height, margin = self.paper
        dpi = self.logicalDpiY() / 72
        usable = max(1, self.viewport().width())
        paper_width = min(width * dpi, usable)
        self.page_width = paper_width
        self.page_height = max(50.0, height * paper_width / width)
        self.page_margin = min(paper_width / 4, margin * paper_width / width)
        if self.lineWrapColumnOrWidth() != round(paper_width):
            self.setLineWrapColumnOrWidth(round(paper_width))
        document = self.document()
        if document.documentMargin() != self.page_margin:
            document.setDocumentMargin(self.page_margin)
        page_size = QSizeF(paper_width, self.page_height)
        if document.pageSize() != page_size:
            document.setPageSize(page_size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.paper is not None:
            self._layout_pages()

    def showEvent(self, event):
        super().showEvent(event)
        if self.paper is not None:
            QTimer.singleShot(0, self._layout_pages)

    def selection_page(self):
        if self.paper is None or self.page_height <= 0:
            return 1
        return self._cursor_page(self.textCursor())

    def _cursor_page(self, cursor):
        caret_y = self.cursorRect(cursor).center().y() + self.verticalScrollBar().value()
        page = int(caret_y // self.page_height) + 1
        return max(1, min(self.document().pageCount(), page))

    def go_to_page(self, number):
        if self.paper is None or self.page_height <= 0:
            return
        number = max(1, min(self.document().pageCount(), number))
        page_top = round((number - 1) * self.page_height)
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(page_top)
        point = QPoint(round(self.page_margin), page_top - scrollbar.value() + round(self.page_margin))
        cursor = self.cursorForPosition(point)
        if self._cursor_page(cursor) == number:
            self.setTextCursor(cursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.paper is None or self.page_height <= 0:
            return
        painter = QPainter(self.viewport())
        offset = self.verticalScrollBar().value()
        count = self.document().pageCount()
        first = max(0, int(offset / self.page_height))
        last = min(count, int((offset + self.viewport().height()) / self.page_height) + 1)
        for page in range(first, last):
            y = page * self.page_height - offset
            if page:
                painter.fillRect(QRectF(0, y - 3, self.page_width, 6), QColor('#dcdce2'))
            painter.setPen(QPen(QColor('#666674')))
            painter.drawText(QRectF(max(0, self.page_width - 89), y + 7, 76, 20),
                             Qt.AlignRight | Qt.AlignVCenter, f'{page + 1} / {count}')
        painter.end()
