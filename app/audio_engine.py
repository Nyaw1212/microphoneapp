"""PortAudio device discovery and full-duplex monitoring on a Qt worker."""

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


class AudioEngine(QObject):
    devices_ready = Signal(object, object, str)
    started = Signal(str)
    stopped = Signal(str)
    telemetry = Signal(float, str)

    def __init__(self):
        super().__init__()
        self.stream = None
        self.controls = (1.0, 0.0)
        self.status = None
        self.dsp = None
        self.callback_count = 0
        self.last_callback_count = 0
        self.last_callback_time = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.poll)

    @Slot(bool)
    def discover(self, refresh):
        try:
            if refresh:
                # PortAudio caches its device list until reinitialization.
                # This app owns the only PortAudio stream, and it is stopped here.
                sd._terminate()
                sd._initialize()
            hosts = sd.query_hostapis()
            devices = []
            duplicates = {}
            for index, info in enumerate(sd.query_devices()):
                host = info["hostapi"]
                host_name = hosts[host]["name"]
                label = f'{info["name"]} ({host_name})'
                count = duplicates.get(label, 0) + 1
                duplicates[label] = count
                key = f"{label} [{count}]"
                if count > 1:
                    label = key
                devices.append(Device(index, label, key, host,
                                      info["max_input_channels"],
                                      info["max_output_channels"],
                                      info["default_samplerate"]))

            # Put WASAPI first on Windows and prefer its system defaults.
            devices.sort(key=lambda device: "WASAPI" not in hosts[device.host]["name"])
            preferred = next((host for host in hosts if "WASAPI" in host["name"]), None)
            defaults = ((preferred["default_input_device"], preferred["default_output_device"])
                        if preferred else tuple(sd.default.device))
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
        self.callback_count += 1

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
        last_error = ""
        for rate, inputs, outputs in product(rates, input_channels, output_channels):
            try:
                sd.check_input_settings(microphone.index, inputs, dtype="float32", samplerate=rate)
                sd.check_output_settings(speaker.index, outputs, dtype="float32", samplerate=rate)
            except (sd.PortAudioError, ValueError) as error:
                last_error = str(error)
                continue

            for block in (0, 256, 512):
                self.dsp = MonitorDSP(rate)
                self.status = None
                try:
                    self.stream = sd.Stream(
                        device=(microphone.index, speaker.index),
                        channels=(inputs, outputs), dtype="float32",
                        samplerate=rate, blocksize=block, latency="low",
                        callback=self.callback,
                    )
                    self.stream.start()
                except (sd.PortAudioError, ValueError) as error:
                    last_error = str(error)
                    cleanup_error = self.release()
                    if cleanup_error:
                        self.stopped.emit(cleanup_error)
                        return
                    continue

                self.last_callback_count = self.callback_count
                self.last_callback_time = monotonic()
                self.timer.start()
                self.started.emit(f"Monitoring at {rate:g} Hz")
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
                    self.telemetry.emit(self.dsp.peak, str(status) if status else "")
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
