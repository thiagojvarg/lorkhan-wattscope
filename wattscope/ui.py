"""Interfaz PySide6 de Lorkhan WattScope.

Responsabilidades: recibir el ID, lanzar la consulta en un hilo de trabajo
(la GUI nunca se bloquea) y presentar los resultados o errores mediante
señales Qt. No conoce detalles HTTP ni de parsing: eso corresponde a
``wattpad_client`` y ``processor``.

El aspecto visual se rige por ``wattscope.theme`` (identidad «Lorkhan
Editorial Tech»): colores, tipografía, espaciado y radios viven ahí, no aquí.
"""

from __future__ import annotations

import sys
import warnings

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from . import EXAMPLE_STORY_ID
from . import processor, wattpad_client
from .theme import SPACING, apply_tone, build_stylesheet, repolish

# requests es opcional: si no está instalado se usa None y el cliente HTTP
# cae automáticamente a urllib (solo librería estándar).
try:
    import requests  # type: ignore
except ImportError:  # pragma: no cover - depende del entorno del usuario
    requests = None

# --- Constantes de presentación -----------------------------------------------

WINDOW_TITLE = "Lorkhan WattScope"
NOT_AVAILABLE = "No disponible"
COVER_WIDTH_PX = 176  # ancho fijo de la portada (formato 2:3 de Wattpad)
COVER_HEIGHT_PX = 264

STATUS_IDLE = "Listo para consultar"
STATUS_QUERYING = "Consultando…"
STATUS_OK = "Consulta correcta"
STATUS_ERROR = "Error en la consulta"

EMPTY_STATE_HINT = "Introducí el ID de una historia y pulsá «Consultar»."
COVER_EMPTY_TEXT = "La portada aparecerá aquí"
COVER_NO_IMAGE_TEXT = "Portada no disponible"


def _fmt_int(value: int | None) -> str:
    """Formatea un entero con separador de miles; 'No disponible' si es None."""
    if value is None:
        return NOT_AVAILABLE
    return f"{value:,}".replace(",", ".")  # estilo español: 1.234.567


def _shorten_url(url: str, limit: int = 46) -> str:
    """Acorta una URL larga para que quebre dentro del marco de la portada."""
    if len(url) <= limit:
        return url
    head = (limit - 1) * 2 // 3
    tail = (limit - 1) - head
    return f"{url[:head]}…{url[-tail:]}"


def _plain(label: QLabel) -> QLabel:
    """Fuerza texto plano: los títulos llegados de Wattpad no son HTML."""
    label.setTextFormat(Qt.PlainText)
    return label


# --- Lógica de consulta (se ejecuta fuera del hilo de la GUI) -----------------


def query_story(story_id: str, session) -> processor.StoryStats:
    """Descarga e interpreta la historia. Propaga WattpadError/ParseError."""
    html = wattpad_client.fetch_story_page(story_id, session=session)
    stats = processor.process_response(html)
    # Validación cruzada sencilla: si el HTML embebido no corresponde a la
    # historia pedida (redirecciones raras), avisar como respuesta inválida.
    clean_id = wattpad_client.normalize_story_id(story_id)
    if stats.story_id is not None and str(stats.story_id) != clean_id:
        raise processor.ParseError(
            "La respuesta no corresponde al ID consultado."
        )
    return stats


class QueryThread(QThread):
    """Descarga la historia y su portada sin tocar los widgets de la GUI."""

    succeeded = Signal(object, object)  # (StoryStats, bytes | None)
    failed = Signal(str)

    def __init__(self, story_id: str, session, parent: QWidget | None = None):
        super().__init__(parent)
        self._story_id = story_id
        self._session = session

    def run(self) -> None:  # noqa: D102 - hilo de trabajo
        try:
            stats = query_story(self._story_id, self._session)
            cover_bytes = None
            if stats.cover_url:
                try:
                    cover_bytes = wattpad_client.fetch_image(
                        stats.cover_url, session=self._session
                    )
                except wattpad_client.WattpadError:
                    cover_bytes = None  # error menor: se mostrará la URL
            self.succeeded.emit(stats, cover_bytes)
        except (wattpad_client.WattpadError, processor.ParseError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # red de seguridad ante fallos inesperados
            self.failed.emit(f"Fallo inesperado: {exc}")


# --- Ventana principal ---------------------------------------------------------


class StatsWindow(QMainWindow):
    """Ventana principal: campo de ID, botón Consultar, resultados y estado."""

    def __init__(self) -> None:
        super().__init__()
        self.session = requests.Session() if requests is not None else None
        self._thread: QueryThread | None = None
        self._closing = False

        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumSize(640, 560)
        self.resize(820, 600)

        self._build_widgets()
        self._clear_results()
        self._set_status(STATUS_IDLE, "idle")

    # -- Construcción de la interfaz --

    def _build_widgets(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(SPACING["page"], SPACING["xxl"],
                                  SPACING["page"], SPACING["xl"])
        layout.setSpacing(0)

        layout.addLayout(self._build_header())
        layout.addSpacing(SPACING["xl"])
        layout.addLayout(self._build_form())
        layout.addSpacing(SPACING["xl"])
        layout.addWidget(self._separator())
        layout.addSpacing(SPACING["lg"])

        self.error_label = _plain(QLabel(""))
        self.error_label.setObjectName("errorMessage")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)
        layout.addSpacing(SPACING["lg"])

        layout.addWidget(self._build_results(), 1)

        self._build_status_bar()

    def _build_header(self) -> QVBoxLayout:
        header = QVBoxLayout()
        header.setSpacing(SPACING["sm"])

        rule = QLabel("")
        rule.setObjectName("accentRule")
        rule.setFixedSize(32, 3)
        header.addWidget(rule)

        title = QLabel("Lorkhan WattScope")
        title.setObjectName("pageTitle")
        header.addWidget(title)

        subtitle = QLabel("Estadísticas directas de Wattpad, sin intermediarios")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)

        return header

    def _build_form(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACING["md"])

        label = QLabel("ID de la historia")
        label.setObjectName("fieldLabel")
        row.addWidget(label)

        self.id_input = QLineEdit(EXAMPLE_STORY_ID)
        self.id_input.setPlaceholderText("401131458 o URL de la historia")
        self.id_input.setClearButtonEnabled(True)
        self.id_input.setMinimumWidth(240)
        self.id_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.id_input.returnPressed.connect(self.on_consultar)
        row.addWidget(self.id_input, 1)

        self.query_button = QPushButton("Consultar")
        self.query_button.setObjectName("primaryButton")
        self.query_button.clicked.connect(self.on_consultar)
        row.addWidget(self.query_button)

        return row

    def _build_results(self) -> QScrollArea:
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(SPACING["xl"])

        self.cover_label = _plain(QLabel(COVER_EMPTY_TEXT))
        self.cover_label.setObjectName("coverFrame")
        self.cover_label.setAlignment(Qt.AlignCenter)
        self.cover_label.setWordWrap(True)
        self.cover_label.setFixedSize(COVER_WIDTH_PX, COVER_HEIGHT_PX)
        body_layout.addWidget(self.cover_label, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(SPACING["xs"])

        self.hint_label = _plain(QLabel(EMPTY_STATE_HINT))
        self.hint_label.setObjectName("hintLabel")
        self.hint_label.setWordWrap(True)
        info.addWidget(self.hint_label)

        self.title_label = _plain(QLabel(""))
        self.title_label.setObjectName("storyTitle")
        self.title_label.setWordWrap(True)
        info.addWidget(self.title_label)

        self.author_label = _plain(QLabel(""))
        self.author_label.setObjectName("storyAuthor")
        info.addWidget(self.author_label)

        info.addSpacing(SPACING["lg"])
        info.addWidget(self._separator())
        info.addSpacing(SPACING["lg"])
        info.addLayout(self._build_stats_grid())
        info.addStretch(1)

        body_layout.addLayout(info, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(body)
        scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        return scroll

    def _build_stats_grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(SPACING["xxl"])
        grid.setVerticalSpacing(SPACING["lg"])
        for column in range(3):
            grid.setColumnStretch(column, 1)

        rows = [
            ("reads", "LECTURAS"),
            ("votes", "VOTOS"),
            ("comments", "COMENTARIOS"),
            ("parts", "PARTES"),
            ("status", "ESTADO DE PUBLICACIÓN"),
        ]

        self.fields: dict[str, QLabel] = {}
        for index, (key, label_text) in enumerate(rows):
            cell = QVBoxLayout()
            cell.setSpacing(SPACING["xs"])

            label = QLabel(label_text)
            label.setObjectName("statLabel")
            cell.addWidget(label)

            value = _plain(QLabel(NOT_AVAILABLE))
            value.setObjectName("statValue")
            value.setWordWrap(True)
            apply_tone(value, "muted")
            cell.addWidget(value)

            grid.addLayout(cell, index // 3, index % 3)
            self.fields[key] = value

        return grid

    @staticmethod
    def _separator() -> QFrame:
        line = QFrame()
        line.setObjectName("separator")
        line.setFrameShape(QFrame.HLine)
        line.setFixedHeight(1)
        return line

    def _build_status_bar(self) -> None:
        bar = QStatusBar()
        bar.setSizeGripEnabled(True)
        self.setStatusBar(bar)

        self.status_label = _plain(QLabel(STATUS_IDLE))
        self.status_label.setObjectName("statusLabel")
        apply_tone(self.status_label, "idle")
        bar.addWidget(self.status_label)

        hint = _plain(QLabel("Conexión directa a wattpad.com"))
        hint.setObjectName("pageSubtitle")
        bar.addPermanentWidget(hint)

    # -- Manejo de eventos --

    def on_consultar(self) -> None:
        """Lanza la consulta en un hilo si no hay otra en curso."""
        if self._closing:
            return
        if self._thread is not None and self._thread.isRunning():
            return  # evitar consultas dobles simultáneas

        story_id = self.id_input.text().strip()
        self._clear_results()
        self._set_status(STATUS_QUERYING, "busy")
        self.query_button.setEnabled(False)
        self.id_input.setEnabled(False)

        self._thread = QueryThread(story_id, self.session, self)
        self._thread.succeeded.connect(self._show_results)
        self._thread.failed.connect(self._show_error)
        self._thread.finished.connect(self._query_finished)
        self._thread.start()

    def _query_finished(self) -> None:
        """Reactiva los controles o cierra la ventana cuando termina la consulta."""
        thread = self.sender()
        if thread is self._thread:
            self._thread = None
            # Evitar retener referencias al hilo terminado.
            if isinstance(thread, QThread):
                thread.deleteLater()

        if self._closing:
            self.close()
            return

        self.query_button.setEnabled(True)
        self.id_input.setEnabled(True)
        self.id_input.setFocus()
        self.id_input.selectAll()

    # -- Presentación de resultados --

    def _clear_results(self) -> None:
        """Estado vacío: sin datos inventados, solo el texto de ausencia."""
        for label in self.fields.values():
            label.setText(NOT_AVAILABLE)
            apply_tone(label, "muted")

        self.hint_label.setVisible(True)
        self.title_label.clear()
        self.author_label.clear()
        self.error_label.clear()
        self.error_label.setVisible(False)

        self.cover_label.clear()
        self.cover_label.setProperty("hasimage", False)
        self.cover_label.setText(COVER_EMPTY_TEXT)
        repolish(self.cover_label)

    def _set_status(self, text: str, tone: str) -> None:
        self.status_label.setText(text)
        apply_tone(self.status_label, tone)

    def _set_value(self, key: str, text: str, available: bool) -> None:
        label = self.fields[key]
        label.setText(text)
        apply_tone(label, None if available else "muted")

    def _show_results(self, stats: processor.StoryStats, cover_bytes: bytes | None) -> None:
        self.hint_label.setVisible(False)
        self.error_label.setVisible(False)

        self.title_label.setText(stats.title or NOT_AVAILABLE)
        self.author_label.setText(
            f"de {stats.author_name}" if stats.author_name else NOT_AVAILABLE
        )

        self._set_value("reads", _fmt_int(stats.read_count), stats.read_count is not None)
        self._set_value("votes", _fmt_int(stats.vote_count), stats.vote_count is not None)
        self._set_value("comments", _fmt_int(stats.comment_count),
                        stats.comment_count is not None)
        self._set_value("parts", _fmt_int(stats.num_parts), stats.num_parts is not None)
        self._set_value("status", stats.publication_status or NOT_AVAILABLE,
                        stats.publication_status is not None)

        self._show_cover(stats.cover_url, cover_bytes)
        self._set_status(STATUS_OK, "ok")

    def _show_cover(self, cover_url: str | None, cover_bytes: bytes | None) -> None:
        """Muestra la portada; si no hay imagen, su URL en texto (sin inventar)."""
        if cover_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(cover_bytes) and not pixmap.isNull():
                scaled = pixmap.scaled(
                    COVER_WIDTH_PX - 8,
                    COVER_HEIGHT_PX - 8,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
                self.cover_label.clear()
                self.cover_label.setProperty("hasimage", True)
                self.cover_label.setPixmap(scaled)
                repolish(self.cover_label)
                return

        self.cover_label.setProperty("hasimage", False)
        self.cover_label.setPixmap(QPixmap())
        if cover_url:
            self.cover_label.setText(
                f"{COVER_NO_IMAGE_TEXT}\n{_shorten_url(cover_url)}"
            )
        else:
            self.cover_label.setText(COVER_NO_IMAGE_TEXT)
        repolish(self.cover_label)

    def _show_error(self, message: str) -> None:
        self._clear_results()
        self.hint_label.setVisible(False)
        self.cover_label.setText(COVER_NO_IMAGE_TEXT)
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        self._set_status(STATUS_ERROR, "error")

    # -- Cierre limpio --

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cierra de forma segura aunque haya una consulta en curso.

        No se usa una espera fija que bloquee la GUI: si el hilo sigue activo,
        se ignora el cierre, se deshabilitan controles y la ventana se cierra
        recién cuando ``finished`` llega a ``_query_finished``.
        """
        thread = self._thread
        if thread is not None and thread.isRunning():
            self._closing = True
            self.query_button.setEnabled(False)
            self.id_input.setEnabled(False)
            self._set_status("Cerrando al finalizar la consulta…", "busy")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                try:
                    thread.succeeded.disconnect(self._show_results)
                except (RuntimeError, TypeError):
                    pass
                try:
                    thread.failed.disconnect(self._show_error)
                except (RuntimeError, TypeError):
                    pass
            event.ignore()
            return
        super().closeEvent(event)


# --- Punto de entrada ----------------------------------------------------------


def run() -> None:
    """Crea la aplicación, aplica el sistema visual e inicia el bucle Qt."""
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(WINDOW_TITLE)
    app.setStyleSheet(build_stylesheet())

    window = StatsWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
