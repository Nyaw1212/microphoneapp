import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.ui import MonitorWindow


def main():
    application = QApplication(sys.argv)
    application.setApplicationName("MicrophoneApp")
    application.setStyle("Fusion")
    application.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    window = MonitorWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
