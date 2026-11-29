import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app.ui import MonitorWindow


def relaunch():
    process = QProcess()
    process.setProgram(sys.executable)
    if getattr(sys, "frozen", False):
        # Start an independent PyInstaller instance with its own extraction directory.
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        process.setProcessEnvironment(environment)
        process.setArguments(sys.argv[1:])
    else:
        process.setArguments(sys.argv)
    started = process.startDetached()
    if not started:
        QMessageBox.warning(None, "MicrophoneApp", f"Could not restart. {process.errorString()}")
    return started


def main():
    application = QApplication(sys.argv)
    application.setApplicationName("MicrophoneApp")
    application.setStyle("Fusion")
    application.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    window = MonitorWindow()
    window.show()
    exit_code = application.exec()
    if window.restart_requested and not relaunch():
        return 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
