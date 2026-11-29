import unittest

import numpy as np

from app.dsp import MonitorDSP


class MonitorDSPTests(unittest.TestCase):
    def test_gain_and_mono_to_stereo(self):
        dsp = MonitorDSP(1000, capacity=7)
        source = np.full((51, 1), 0.2, dtype=np.float32)
        output = np.empty((51, 2), dtype=np.float32)

        dsp.process(source, output, 2.0, 0.5)

        np.testing.assert_allclose(output[-30:], 0.2)
        np.testing.assert_array_equal(output[:, 0], output[:, 1])
        self.assertAlmostEqual(dsp.peak, 0.2)

    def test_ramp_continues_across_callbacks_and_mute_reaches_zero(self):
        dsp = MonitorDSP(1000)
        source = np.full((10, 1), 0.5, dtype=np.float32)
        output = np.empty_like(source)

        dsp.process(source, output, 1.0, 1.0)
        np.testing.assert_allclose(output[:, 0], np.linspace(0.025, 0.25, 10))
        dsp.process(source, output, 1.0, 1.0)
        np.testing.assert_allclose(output[:, 0], np.linspace(0.275, 0.5, 10))
        dsp.process(source, output, 1.0, 0.0)
        np.testing.assert_allclose(output[:, 0], np.linspace(0.475, 0.25, 10))
        dsp.process(source, output, 1.0, 0.0)
        dsp.process(source, output, 1.0, 0.0)
        np.testing.assert_array_equal(output, 0.0)
        self.assertEqual(dsp.peak, 0.5)

    def test_soft_limiter_is_bounded_monotonic_and_symmetric(self):
        dsp = MonitorDSP(1000)
        warmup = np.zeros((20, 1), dtype=np.float32)
        dsp.process(warmup, np.empty_like(warmup), 2.0, 1.0)
        source = np.array([-1, -0.5, -0.4, 0, 0.4, 0.5, 1], dtype=np.float32)[:, None]
        output = np.empty_like(source)

        dsp.process(source, output, 2.0, 1.0)

        self.assertTrue(np.all(np.diff(output[:, 0]) > 0))
        self.assertLessEqual(np.max(np.abs(output)), 1.0)
        np.testing.assert_allclose(output, -output[::-1])
        self.assertAlmostEqual(float(output[4, 0]), 0.8)
        self.assertLess(float(output[5, 0]), 1.0)


if __name__ == "__main__":
    unittest.main()
