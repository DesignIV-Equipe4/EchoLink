from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def apply_dark_fusion(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0F1117"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#E5E7EB"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#0F1117"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#161922"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#F3F4F6"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#1F2433"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#E5E7EB"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#2563EB"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6B7280"))
    app.setPalette(pal)


# Palettes sémantiques pour les badges (bg, fg)
PILL_PALETTE: dict[str, tuple[str, str]] = {
    "neutral": ("#374151", "#E5E7EB"),
    "muted": ("#1F2937", "#9CA3AF"),
    "info": ("#1D4ED8", "#FFFFFF"),
    "success": ("#065F46", "#D1FAE5"),
    "success_bright": ("#065F46", "#ECFDF5"),
    "warn": ("#92400E", "#FEF3C7"),
    "danger": ("#991B1B", "#FEE2E2"),
}

# Teintes de fond pour les lignes de tableaux (Debug & Erreurs)
ROW_TINTS: dict[str, QColor] = {
    "TX": QColor("#152232"),
    "RX": QColor("#16231D"),
    "EMCY": QColor("#3B1619"),
    "INFO": QColor("#152232"),
    "WARN": QColor("#332914"),
    "ERROR": QColor("#3B1619"),
    "FATAL": QColor("#4C1116"),
    "DEFAULT": QColor("#1F2937"),
}

LED_COLORS: dict[bool, str] = {
    True: "#10B981",
    False: "#EF4444",
}


STYLESHEET = """
QMainWindow {
    background-color: #0F1117;
}
QWidget {
    color: #E5E7EB;
    font-family: 'Segoe UI', 'Inter', sans-serif;
    font-size: 13px;
}
QLabel {
    background-color: transparent;
    border: none;
}
QFrame#Card {
    background-color: #161922;
    border: 1px solid #242938;
    border-radius: 10px;
}
QFrame#SegContainer {
    background-color: #161922;
    border: 1px solid #242938;
    border-radius: 8px;
}
QLabel#Title {
    font-size: 15px;
    font-weight: 600;
    color: #F9FAFB;
}
QLabel#Muted {
    color: #9CA3AF;
    font-size: 12px;
}
QLabel#MonoValue {
    font-family: 'Consolas', 'JetBrains Mono', monospace;
    font-weight: 600;
    color: #F3F4F6;
}
QLabel#BigMetric {
    font-size: 30px;
    font-weight: 700;
    font-family: 'Consolas', 'JetBrains Mono', monospace;
    color: #F9FAFB;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #0F1117;
    border: 1px solid #2A3042;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 24px;
    color: #F3F4F6;
}
QComboBox {
    padding-right: 24px;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #3B82F6;
}
QPlainTextEdit {
    background-color: #0F1117;
    border: 1px solid #242938;
    border-radius: 6px;
    padding: 6px 8px;
    color: #D1D5DB;
    font-family: 'Consolas', 'JetBrains Mono', monospace;
    font-size: 12px;
}
QPushButton {
    background-color: #1F2433;
    border: 1px solid #2E3548;
    border-radius: 7px;
    padding: 6px 14px;
    min-height: 20px;
    color: #F3F4F6;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #282F42;
}
QPushButton:checked {
    background-color: #242B3D;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
}
QPushButton#IconBtn {
    padding: 0px;
    min-height: 0px;
    border-radius: 6px;
}
QPushButton#Primary {
    background-color: #2563EB;
    border: none;
    color: #FFFFFF;
    font-weight: 600;
    padding: 6px 18px;
}
QPushButton#Primary:hover { background-color: #1D4ED8; }
QPushButton#Danger {
    background-color: #DC2626;
    border: none;
    color: #FFFFFF;
    font-weight: 600;
    padding: 6px 18px;
}
QPushButton#Danger:hover { background-color: #B91C1C; }
QPushButton#Warning {
    background-color: #EAB308;
    border: none;
    color: #111827;
    font-weight: 600;
    padding: 6px 18px;
}
QPushButton#Warning:hover { background-color: #FACC15; }
QPushButton#Primary:disabled,
QPushButton#Danger:disabled,
QPushButton#Warning:disabled {
    background-color: #3B3E46;
    border: 1px solid #4B505A;
    color: #858A93;
}
QPushButton#Success {
    background-color: #059669;
    border: none;
    color: #FFFFFF;
    font-weight: 600;
    padding: 6px 16px;
}
QPushButton#Success:hover { background-color: #047857; }
QPushButton#SegBtn {
    border-radius: 6px;
    padding: 6px 18px;
    background-color: transparent;
    border: 1px solid transparent;
    color: #9CA3AF;
    font-weight: 600;
}
QPushButton#SegBtn:hover {
    color: #E5E7EB;
}
QPushButton#SegBtn:checked {
    background-color: #242B3D;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
}
QPushButton#IoTile {
    background-color: #12151E;
    border: 1px solid #2A3042;
    border-radius: 8px;
    padding: 10px 12px;
    font-weight: 600;
    color: #9CA3AF;
}
QPushButton#IoTile:hover {
    border: 1px solid #3B445E;
    color: #E5E7EB;
}
QPushButton#IoTile:checked {
    background-color: #064E3B;
    border: 1px solid #10B981;
    color: #ECFDF5;
}
QPushButton:disabled {
    opacity: 0.45;
    color: #6B7280;
    background-color: #141720;
    border: 1px solid #1E2230;
}
QProgressBar {
    background-color: #0F1117;
    border: 1px solid #242938;
    border-radius: 4px;
    max-height: 8px;
}
QProgressBar::chunk {
    background-color: #3B82F6;
    border-radius: 3px;
}
QTabWidget::pane {
    border: none;
    margin-top: 6px;
}
QTabBar::tab {
    background: transparent;
    color: #9CA3AF;
    padding: 8px 18px;
    border-bottom: 2px solid transparent;
    font-weight: 500;
}
QTabBar::tab:hover {
    color: #E5E7EB;
}
QTabBar::tab:selected {
    color: #F9FAFB;
    border-bottom: 2px solid #3B82F6;
    font-weight: 600;
}
QTableWidget {
    background-color: #161922;
    border: 1px solid #242938;
    border-radius: 8px;
    gridline-color: #202534;
    font-family: 'Consolas', 'JetBrains Mono', monospace;
    font-size: 12px;
}
QTableWidget::item:selected {
    background-color: #2563EB;
    color: #FFFFFF;
}
QTableCornerButton::section {
    background-color: #12151E;
    border: none;
    border-bottom: 1px solid #242938;
}
QHeaderView::section {
    background-color: #12151E;
    color: #9CA3AF;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #242938;
    font-family: 'Segoe UI', sans-serif;
    font-weight: 600;
}
QSplitter::handle {
    background-color: #242938;
    height: 3px;
    margin: 2px 0px;
    border-radius: 1px;
}
QSplitter::handle:hover {
    background-color: #3B82F6;
}
QScrollBar:vertical {
    background: #0F1117;
    width: 10px;
    margin: 0px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #2A3042;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #3B445E;
}
QScrollBar:horizontal {
    background: #0F1117;
    height: 10px;
    margin: 0px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #2A3042;
    min-width: 24px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background: #3B445E;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0px;
    height: 0px;
    border: none;
    background: none;
}
QToolTip {
    background-color: #1F2433;
    color: #F3F4F6;
    border: 1px solid #3B445E;
    border-radius: 5px;
    padding: 4px 8px;
}
QStatusBar {
    background-color: #0F1117;
    color: #9CA3AF;
    border-top: 1px solid #1E2230;
}
"""


def pill_style(bg: str, fg: str = "#FFFFFF") -> str:
    return (
        f"background-color: {bg}; color: {fg}; border-radius: 12px; "
        "padding: 4px 12px; font-weight: 600; font-size: 12px;"
    )


def pill_preset(variant: str) -> str:
    bg, fg = PILL_PALETTE.get(variant, PILL_PALETTE["neutral"])
    return pill_style(bg, fg)


def led_style(connected: bool, radius: int = 5) -> str:
    return f"background-color: {LED_COLORS[connected]}; border-radius: {radius}px; border: none;"