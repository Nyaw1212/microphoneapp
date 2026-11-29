import unittest
from unittest.mock import Mock, patch

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QCoreApplication

from app.audio_engine import AudioEngine, Device


class AudioEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.engine = AudioEngine()
        self.addCleanup(self.engine.stop)
        self.microphone = Device(1, "Microphone", "mic", 0, 1, 0, 48000)
        self.speaker = Device(2, "Speaker", "speaker", 0, 0, 2, 48000)
        self.stream = Mock(active=True)
        for name in ("check_input_settings", "check_output_settings"):
            patcher = patch(f"app.audio_engine.sd.{name}")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_windows_discovery_lists_only_wasapi_endpoints(self):
        hosts = [
            {"name": "MME"},
            {"name": "Windows WASAPI", "default_input_device": 1, "default_output_device": 2},
        ]
        devices = [
            {"name": "Microphone", "hostapi": 0, "max_input_channels": 1,
             "max_output_channels": 0, "default_samplerate": 48000},
            {"name": "Microphone", "hostapi": 1, "max_input_channels": 1,
             "max_output_channels": 0, "default_samplerate": 48000},
            {"name": "Speaker", "hostapi": 1, "max_input_channels": 0,
             "max_output_channels": 2, "default_samplerate": 48000},
            {"name": "Speaker [Loopback]", "hostapi": 1, "max_input_channels": 2,
             "max_output_channels": 0, "default_samplerate": 48000},
        ]
        results = []
        self.engine.devices_ready.connect(lambda *args: results.append(args))
        with (patch("app.audio_engine.sys.platform", "win32"),
              patch.object(self.engine, "owns_com", True),
              patch("app.audio_engine.sd.query_hostapis", return_value=hosts),
              patch("app.audio_engine.sd.query_devices", return_value=devices)):
            self.engine.discover(False)
        visible, defaults, error = results[0]

        self.assertEqual([device.index for device in visible], [1, 2])
        self.assertEqual([device.label for device in visible], ["Microphone", "Speaker"])
        self.assertEqual(visible[0].key, "Microphone (Windows WASAPI) [1]")
        self.assertEqual(defaults, (1, 2))
        self.assertEqual(error, "")

    def test_retries_block_size_and_closes_each_session(self):
        with patch("app.audio_engine.sd.Stream", side_effect=[
            sd.PortAudioError("unsupported buffer"), self.stream, self.stream
        ]) as open_stream:
            self.engine.start(self.microphone, self.speaker)
            self.assertEqual([call.kwargs["blocksize"] for call in open_stream.call_args_list],
                             [0, 256])
            self.assertEqual(open_stream.call_args.kwargs["device"], (1, 2))
            self.engine.set_controls(100, 25, True)
            samples = np.full((64, 1), 0.5, dtype=np.float32)
            output = np.empty((64, 2), dtype=np.float32)
            self.engine.callback(samples, output, 64, None, None)
            np.testing.assert_array_equal(output, 0.0)
            self.assertEqual(self.engine.dsp.peak, 0.5)
            self.engine.stop()

            self.engine.start(self.microphone, self.speaker)
            self.engine.stop()
            self.assertEqual(self.stream.close.call_count, 2)
            self.assertIsNone(self.engine.stream)

    def test_different_wasapi_mix_rates_enable_system_conversion(self):
        microphone = Device(1, "Microphone", "mic", 2, 1, 0, 48000, wasapi=True)
        speaker = Device(2, "Bluetooth", "speaker", 2, 0, 2, 44100, wasapi=True)
        conversion = object()
        with (patch("app.audio_engine.sd.WasapiSettings", return_value=conversion) as settings,
              patch("app.audio_engine.sd.Stream", return_value=self.stream) as stream):
            self.engine.start(microphone, speaker)
            settings.assert_called_once_with(auto_convert=True)
            self.assertEqual(stream.call_args.kwargs["extra_settings"], (conversion, conversion))
            self.assertEqual(stream.call_args.kwargs["samplerate"], 44100)

    def test_input_check_measures_signal_without_opening_a_speaker(self):
        telemetry = []
        self.engine.telemetry.connect(lambda peak, warning: telemetry.append(peak))
        with (patch("app.audio_engine.sd.InputStream", return_value=self.stream) as capture,
              patch("app.audio_engine.sd.Stream") as duplex):
            self.engine.start_input_check(self.microphone)
            duplex.assert_not_called()
            self.assertEqual(capture.call_args.kwargs["device"], self.microphone.index)
            callback = capture.call_args.kwargs["callback"]
            callback(np.zeros((8, 1), dtype=np.float32), 8, None, None)
            self.engine.poll()
            callback(np.array([[-0.25]], dtype=np.float32), 1, None, None)
            self.engine.poll()
            self.engine.stop()

        self.assertEqual(telemetry, [0.0, 0.25])
        self.stream.close.assert_called_once_with(ignore_errors=False)

    def test_inactive_stream_is_closed_and_reports_error(self):
        errors = []
        self.engine.stopped.connect(errors.append)
        with patch("app.audio_engine.sd.Stream", return_value=self.stream):
            self.engine.start(self.microphone, self.speaker)
            self.stream.active = False
            self.engine.poll()

        self.stream.close.assert_called_once_with(ignore_errors=False)
        self.assertIsNone(self.engine.stream)
        self.assertIn("stopped unexpectedly", errors[0])


if __name__ == "__main__":
    unittest.main()
