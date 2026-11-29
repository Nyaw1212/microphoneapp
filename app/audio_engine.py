"""PortAudio device discovery and full-duplex monitoring on a Qt worker."""

import ctypes
import sys
from dataclasses import dataclass
from itertools import product
from time import monotonic

import sounddevice as sd
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from app.dsp import MonitorDSP


@dataclass(frozen=True)
class Device:
    index: int
    label: str
    key: str
    host: int
    inputs: int
    outputs: int
    rate: float
    wasapi: bool = False


class AudioEngine(QObject):
    devices_ready = Signal(object, object, str)
    started = Signal(str, bool)
    stopped = Signal(str)
    shutdown_complete = Signal(str)
    telemetry = Signal(float, str)

    def __init__(self):
        super().__init__()
        self.stream = None
        self.owns_com = False
        self.controls = (1.0, 0.0)
        self.status = None
        self.dsp = None
        self.peak = 0.0
        self.meter_decay_frames = 1.0
        self.callback_count = 0
        self.last_callback_count = 0
        self.last_callback_time = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.poll)

    @Slot(bool)
    def discover(self, refresh):
        try:
            if sys.platform == "win32" and not self.owns_com:
                # WASAPI opens and starts streams on this thread using COM.
                result = ctypes.windll.ole32.CoInitializeEx(None, 0)
                if result < 0 and result != -2147417850:  # RPC_E_CHANGED_MODE
                    raise RuntimeError(f"Windows COM initialization failed ({result:#x}).")
                self.owns_com = result >= 0
            if refresh:
                # PortAudio caches its device list until reinitialization.
                # This app owns the only PortAudio stream, and it is stopped here.
                sd._terminate()
                sd._initialize()
            hosts = sd.query_hostapis()
            wasapi = next((index for index, host in enumerate(hosts)
                           if host["name"] == "Windows WASAPI"), None)
            windows = sys.platform == "win32"
            if windows and wasapi is None:
                self.devices_ready.emit([], (-1, -1), "Windows audio devices are unavailable.")
                return

            devices = []
            duplicates = {}
            for index, info in enumerate(sd.query_devices()):
                host = info["hostapi"]
                name = info["name"]
                if windows and (host != wasapi or name.endswith("[Loopback]")):
                    continue
                qualified_name = f'{name} ({hosts[host]["name"]})'
                count = duplicates.get(qualified_name, 0) + 1
                duplicates[qualified_name] = count
                # Keep saved WASAPI selections valid after removing the API suffix.
                key = f"{qualified_name} [{count}]"
                label = name if windows else qualified_name
                if count > 1:
                    label = f"{label} [{count}]"
                devices.append(Device(index, label, key, host,
                                      info["max_input_channels"],
                                      info["max_output_channels"],
                                      info["default_samplerate"], host == wasapi))

            defaults = tuple(sd.default.device)
            if wasapi is not None:
                host = hosts[wasapi]
                defaults = (host["default_input_device"], host["default_output_device"])
            self.devices_ready.emit(devices, defaults, "")
        except (sd.PortAudioError, ValueError, RuntimeError) as error:
            self.devices_ready.emit([], (-1, -1), f"Could not list audio devices. {error}")

    @Slot(int, int, bool)
    def set_controls(self, input_gain, output_level, muted):
        self.controls = (input_gain / 100, 0.0 if muted else output_level / 100)

    def callback(self, indata, outdata, frames, timing, status):
        if status:
            self.status = status
        input_gain, output_gain = self.controls
        self.dsp.process(indata, outdata, input_gain, output_gain)
        self.update_peak(self.dsp.peak, frames)

    def input_callback(self, indata, frames, timing, status):
        if status:
            self.status = status
        peak = max(float(indata.max()), -float(indata.min())) if frames else 0.0
        self.update_peak(min(1.0, peak), frames)

    def update_peak(self, peak, frames):
        # Hold brief peaks long enough to be visible at the GUI polling rate.
        self.peak = max(peak, self.peak * (0.1 ** (frames / self.meter_decay_frames)))
        self.callback_count += 1

    def prepare_meter(self, rate):
        self.status = None
        self.peak = 0.0
        self.meter_decay_frames = max(1.0, rate * 0.35)

    def report_started(self, description, input_only):
        self.last_callback_count = self.callback_count
        self.last_callback_time = monotonic()
        self.timer.start()
        self.started.emit(description, input_only)

    @Slot(object)
    def start_input_check(self, microphone):
        rates = dict.fromkeys(rate for rate in (microphone.rate, 48000, 44100) if rate > 0)
        channels = (1, 2) if microphone.inputs >= 2 else (1,)
        last_error = ""
        for rate, inputs in product(rates, channels):
            self.prepare_meter(rate)
            try:
                self.stream = sd.InputStream(
                    device=microphone.index, channels=inputs, dtype="float32",
                    samplerate=rate, blocksize=0, latency="low",
                    callback=self.input_callback,
                )
                self.stream.start()
            except (sd.PortAudioError, ValueError) as error:
                last_error = str(error)
                cleanup_error = self.release()
                if cleanup_error:
                    self.stopped.emit(cleanup_error)
                    return
                continue

            self.report_started("Checking microphone signal. Speak into the selected microphone.", True)
            return

        self.stopped.emit(
            "Could not open the microphone. Check its connection and Windows desktop app "
            f"microphone permissions, or select a different microphone. {last_error}"
        )

    @Slot(object, object)
    def start(self, microphone, speaker):
        if microphone.host != speaker.host:
            self.stopped.emit(
                "Select a microphone and speaker with the same audio API, such as Windows WASAPI."
            )
            return

        rates = dict.fromkeys(rate for rate in (speaker.rate, microphone.rate, 48000, 44100)
                              if rate > 0)
        input_channels = (1, 2) if microphone.inputs >= 2 else (1,)
        output_channels = (2, 1) if speaker.outputs >= 2 else (1,)
        # Shared-mode WASAPI can bridge different endpoint mix rates, such as
        # a USB microphone at 48 kHz and a Bluetooth output at 44.1 kHz.
        conversion = None
        if microphone.wasapi and speaker.wasapi and microphone.rate != speaker.rate:
            conversion = sd.WasapiSettings(auto_convert=True)

        last_error = ""
        for rate, inputs, outputs in product(rates, input_channels, output_channels):
            try:
                sd.check_input_settings(
                    microphone.index, inputs, dtype="float32",
                    samplerate=rate, extra_settings=conversion,
                )
                sd.check_output_settings(
                    speaker.index, outputs, dtype="float32",
                    samplerate=rate, extra_settings=conversion,
                )
            except (sd.PortAudioError, ValueError) as error:
                last_error = str(error)
                continue

            for block in (0, 256, 512):
                self.dsp = MonitorDSP(rate)
                self.prepare_meter(rate)
                try:
                    self.stream = sd.Stream(
                        device=(microphone.index, speaker.index),
                        channels=(inputs, outputs), dtype="float32",
                        samplerate=rate, blocksize=block, latency="low",
                        extra_settings=(conversion, conversion), callback=self.callback,
                    )
                    self.stream.start()
                except (sd.PortAudioError, ValueError) as error:
                    last_error = str(error)
                    cleanup_error = self.release()
                    if cleanup_error:
                        self.stopped.emit(cleanup_error)
                        return
                    continue

                self.report_started(f"Monitoring at {rate:g} Hz", False)
                return

        self.dsp = None
        self.stopped.emit(
            "Could not start this device pair. Check that both devices are connected, "
            "Windows microphone access is enabled, and neither device is in exclusive "
            f"use. Try another pair with the same audio API. {last_error}"
        )

    @Slot()
    def poll(self):
        try:
            if self.stream.active:
                now = monotonic()
                if self.callback_count != self.last_callback_count:
                    self.last_callback_count = self.callback_count
                    self.last_callback_time = now
                if now - self.last_callback_time < 2.0:
                    status = self.status
                    self.telemetry.emit(self.peak, str(status) if status else "")
                    return
            error = "Audio stopped unexpectedly. Check the devices and refresh the device list."
        except sd.PortAudioError as exc:
            error = f"Audio device error. Check the devices and refresh the device list. {exc}"
        cleanup_error = self.release()
        self.stopped.emit(f"{error} {cleanup_error}".strip())

    def release(self):
        self.timer.stop()
        stream, self.stream = self.stream, None
        errors = []
        if stream is not None:
            try:
                if stream.active:
                    stream.abort(ignore_errors=False)
            except sd.PortAudioError as error:
                errors.append(str(error))
            try:
                stream.close(ignore_errors=False)
            except sd.PortAudioError as error:
                errors.append(str(error))
        self.dsp = None
        self.status = None
        return f"Could not cleanly stop audio. {' '.join(errors)}" if errors else ""

    @Slot()
    def stop(self):
        self.stopped.emit(self.release())

    @Slot()
    def shutdown(self):
        error = self.release()
        if self.owns_com:
            ctypes.windll.ole32.CoUninitialize()
            self.owns_com = False
        self.shutdown_complete.emit(error)
