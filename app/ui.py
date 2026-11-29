"""Main window and queued commands to the audio worker."""

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QProgressBar, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from app.audio_engine import AudioEngine
from app.settings import Settings, config_path


class MonitorWindow(QWidget):
    discover = Signal(bool)
    start_audio = Signal(object, object)
    start_input_check = Signal(object)
    stop_audio = Signal()
    shutdown_audio = Signal()
    controls_changed = Signal(int, int, bool)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("MicrophoneApp")
        self.resize(640, 380)
        self.path = config_path()
        settings_error = ""
        try:
            self.settings = Settings.load(self.path)
        except (OSError, ValueError) as error:
            self.settings = Settings()
            settings_error = f"Could not read settings. Defaults loaded. {error}"

        self.microphone = self.device_box()
        self.speaker = self.device_box()
        self.refresh_button = QPushButton("Refresh devices")
        self.refresh_button.clicked.connect(lambda: self.scan(True))
        self.restart_button = QPushButton("Restart app")
        self.restart_button.clicked.connect(self.restart_application)
        self.restart_requested = False
        self.start_button = QPushButton("Start monitoring")
        self.start_button.clicked.connect(self.start_monitoring)
        self.stop_button = QPushButton("Stop monitoring")
        self.stop_button.clicked.connect(self.stop_monitoring)
        self.mute = QCheckBox("Mute monitoring")
        self.mute.setChecked(True)
        self.mute.toggled.connect(self.send_controls)

        self.input_gain, input_control = self.level_control(200, self.settings.input_gain)
        self.output_level, output_control = self.level_control(100, self.settings.output_level)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setFormat("Idle")
        self.check_button = QPushButton("Check mic signal")
        self.check_button.clicked.connect(self.check_mic_signal)
        self.meter.setAccessibleName("Live microphone peak before gain")

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("&Microphone", self.microphone)
        form.addRow("&Speaker", self.speaker)
        form.addRow("&Input gain", input_control)
        form.labelForField(input_control).setBuddy(self.input_gain)
        form.addRow("&Output monitoring volume", output_control)
        form.labelForField(output_control).setBuddy(self.output_level)
        input_meter = QHBoxLayout()
        input_meter.addWidget(self.meter, stretch=1)
        input_meter.addWidget(self.check_button)
        form.addRow("Input peak (pre-gain)", input_meter)

        buttons = QHBoxLayout()
        for widget in (self.start_button, self.stop_button, self.mute):
            buttons.addWidget(widget)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(self.message("Feedback can be loud. Use headphones or position "
                                      "speakers away from the microphone."))
        layout.addLayout(form)
        utilities = QHBoxLayout()
        utilities.addWidget(self.refresh_button)
        utilities.addStretch()
        utilities.addWidget(self.restart_button)
        layout.addLayout(utilities)
        layout.addLayout(buttons)
        self.status = self.message("Looking for audio devices…")
        self.audio_warning = self.message("")
        layout.addWidget(self.status)
        layout.addWidget(self.audio_warning)
        if settings_error:
            layout.addWidget(self.message(settings_error))
        layout.addStretch()

        self.closing = False
        self.thread = QThread(self)
        self.engine = AudioEngine()
        self.engine.moveToThread(self.thread)
        self.discover.connect(self.engine.discover)
        self.start_audio.connect(self.engine.start)
        self.start_input_check.connect(self.engine.start_input_check)
        self.stop_audio.connect(self.engine.stop)
        self.shutdown_audio.connect(self.engine.shutdown)
        self.controls_changed.connect(self.engine.set_controls)
        self.engine.devices_ready.connect(self.show_devices)
        self.engine.started.connect(self.on_started)
        self.engine.stopped.connect(self.on_stopped)
        self.engine.shutdown_complete.connect(self.on_shutdown)
        self.engine.telemetry.connect(self.update_telemetry)
        self.thread.finished.connect(self.engine.deleteLater)
        self.thread.finished.connect(self.finish_close)
        self.thread.start()
        self.scan(False)

    @staticmethod
    def message(text):
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    @staticmethod
    def device_box():
        box = QComboBox()
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(18)
        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return box

    def level_control(self, maximum, value):
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, maximum)
        slider.setValue(value)
        percentage = QLabel(f"{value}%")
        percentage.setMinimumWidth(42)
        slider.valueChanged.connect(lambda level: percentage.setText(f"{level}%"))
        slider.valueChanged.connect(self.send_controls)
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(slider)
        row.addWidget(percentage)
        return slider, container

    def set_state(self, state, message):
        idle = state == "idle"
        self.microphone.setEnabled(idle)
        self.speaker.setEnabled(idle)
        self.refresh_button.setEnabled(idle)
        self.start_button.setEnabled(
            idle and self.microphone.count() > 0 and self.speaker.count() > 0
        )
        checking = state == "checking"
        self.check_button.setText("Stop mic check" if checking else "Check mic signal")
        self.check_button.setEnabled(checking or (idle and self.microphone.count() > 0))
        self.stop_button.setEnabled(state == "running")
        self.status.setText(message)
        self.capturing = checking or state == "running"
        self.checking = checking
        if self.capturing:
            self.meter.setFormat("Waiting for input…")
        else:
            self.meter.setValue(0)
            self.meter.setFormat("Idle")
            self.audio_warning.clear()

    def selection(self, box, fallback):
        device = box.currentData()
        return device.key if device else fallback

    def scan(self, refresh):
        self.wanted = (
            self.selection(self.microphone, self.settings.microphone),
            self.selection(self.speaker, self.settings.speaker),
        )
        self.set_state("busy", "Looking for audio devices…")
        self.discover.emit(refresh)

    @Slot(object, object, str)
    def show_devices(self, devices, defaults, error):
        if self.closing:
            return
        for box, direction, preferred, default in zip(
            (self.microphone, self.speaker), ("inputs", "outputs"), self.wanted, defaults
        ):
            box.clear()
            saved_index = default_index = -1
            for device in devices:
                if getattr(device, direction):
                    index = box.count()
                    box.addItem(device.label, device)
                    box.setItemData(index, device.label, Qt.ItemDataRole.ToolTipRole)
                    if device.key == preferred:
                        saved_index = index
                    if device.index == default:
                        default_index = index
            if box.count():
                box.setCurrentIndex(next(index for index in (saved_index, default_index, 0)
                                         if index >= 0))
        if not error and (not self.microphone.count() or not self.speaker.count()):
            error = "Connect a microphone and speaker, then refresh the device list."
        self.set_state("idle", error or "Stopped")

    def send_controls(self):
        self.controls_changed.emit(
            self.input_gain.value(), self.output_level.value(), self.mute.isChecked()
        )

    def check_mic_signal(self):
        if self.checking:
            self.stop_monitoring()
            return
        self.set_state("busy", "Opening microphone…")
        self.start_input_check.emit(self.microphone.currentData())

    def start_monitoring(self):
        self.set_state("busy", "Opening audio stream…")
        self.send_controls()
        self.start_audio.emit(self.microphone.currentData(), self.speaker.currentData())

    def stop_monitoring(self):
        self.set_state("busy", "Stopping audio…")
        self.stop_audio.emit()

    @Slot(str, bool)
    def on_started(self, description, input_only):
        if not self.closing:
            self.set_state("checking" if input_only else "running", description)

    @Slot(str)
    def on_stopped(self, error):
        if not self.closing:
            self.set_state("idle", error or "Stopped")

    @Slot(str)
    def on_shutdown(self, error):
        self.close_audio_error = error
        self.thread.quit()

    @Slot(float, str)
    def update_telemetry(self, peak, warning):
        if self.capturing and not self.closing:
            self.meter.setValue(round(100 * peak))
            signal = "Signal detected" if peak >= 0.001 else "No signal detected"
            self.meter.setFormat(f"{signal} · {100 * peak:.1f}%")
            self.audio_warning.setText(f"Audio stream reported {warning}." if warning else "")

    @Slot()
    def finish_close(self):
        self.close()

    def restart_application(self):
        self.restart_requested = True
        self.close()

    def closeEvent(self, event):
        if not self.closing:
            self.closing = True
            self.restart_button.setEnabled(False)
            self.close_audio_error = ""
            self.set_state("busy", "Closing audio…")
            self.shutdown_audio.emit()
        if self.thread.isRunning():
            event.ignore()
            return

        settings = Settings(
            self.selection(self.microphone, self.wanted[0]),
            self.selection(self.speaker, self.wanted[1]),
            self.input_gain.value(),
            self.output_level.value(),
        )
        error = self.close_audio_error
        try:
            settings.save(self.path)
        except OSError as exc:
            error = f"{error}\nCould not save settings. {exc}".strip()
        if error:
            QMessageBox.warning(self, "MicrophoneApp", error)
        event.accept()
