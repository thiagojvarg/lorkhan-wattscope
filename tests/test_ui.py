"""Pruebas de comportamiento de UI crítico (cierre seguro)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
    from PySide6.QtWidgets import QApplication  # noqa: E402

    from wattscope.ui import QueryThread, StatsWindow  # noqa: E402
except Exception as exc:  # pragma: no cover - depende del entorno
    pytest.skip(
        f"PySide6 no disponible para pruebas Qt: {exc}",
        allow_module_level=True,
    )


class SlowThread(QueryThread):
    def run(self) -> None:  # noqa: D401 - comportamiento de prueba
        self.msleep(150)
        self.failed.emit("cancelada por cierre")


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_close_event_defers_while_query_thread_running() -> None:
    app = _app()
    window = StatsWindow()
    window.show()

    thread = SlowThread("1", None, window)
    window._thread = thread
    window.query_button.setEnabled(False)
    window.id_input.setEnabled(False)
    thread.finished.connect(window._query_finished)
    thread.start()

    window.close()
    app.processEvents()

    assert window.isVisible()
    assert window._closing is True
    assert not window.query_button.isEnabled()
    assert not window.id_input.isEnabled()
    assert "Cerrando" in window.status_label.text()

    loop = QEventLoop()
    thread.finished.connect(loop.quit)
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    app.processEvents()

    assert window._thread is None
    assert not window.isVisible()
