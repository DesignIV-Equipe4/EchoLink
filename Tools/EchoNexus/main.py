import sys
from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow
from ui.theme import apply_dark_fusion


def main() -> int:
    app = QApplication(sys.argv)
    apply_dark_fusion(app)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())