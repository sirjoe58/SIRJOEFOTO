"""Avvio di SirJoe Foto."""
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "sirjoefoto"


def main():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QIcon
    from sirjoefoto.core.config import resource_path, APP_NAME
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SirJoe.Foto")
        except Exception:
            pass
    from PySide6.QtCore import Qt, QCoreApplication
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    try:  # la mappa va inizializzata prima dell'applicazione
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    ico = resource_path("assets/sirjoefoto.ico")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    from sirjoefoto.ui.main_window import MainWindow
    w = MainWindow()
    w.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
