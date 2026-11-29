"""In-place audio processing shared by the stream and hardware-free tests."""

import numpy as np


class MonitorDSP:
    def __init__(self, sample_rate, capacity=2048):
        self.gain = 0.0
        self.peak = 0.0
        self.ramp_frames = max(1, round(sample_rate * 0.02))
        self.samples = np.empty(capacity, dtype=np.float32)
        self.magnitude = np.empty_like(self.samples)
        self.ramp = np.empty_like(self.samples)
        self.indices = np.arange(1, capacity + 1, dtype=np.float32)
        self.target = 0.0
        self.remaining = 0

    def process(self, indata, outdata, input_gain, output_gain):
        if output_gain != self.target:
            self.target = output_gain
            self.remaining = self.ramp_frames

        peak = 0.0
        for start in range(0, len(indata), len(self.samples)):
            source = indata[start:start + len(self.samples), 0]
            size = len(source)
            samples = self.samples[:size]
            magnitude = self.magnitude[:size]
            np.abs(source, out=magnitude)
            peak = max(peak, float(magnitude.max()))
            np.multiply(source, input_gain, out=samples)

            if self.remaining:
                count = min(size, self.remaining)
                step = (self.target - self.gain) / self.remaining
                ramp = self.ramp[:count]
                np.multiply(self.indices[:count], step, out=ramp)
                np.add(ramp, self.gain, out=ramp)
                samples[:count] *= ramp
                self.gain += step * count
                self.remaining -= count
                if not self.remaining:
                    self.gain = self.target
                samples[count:] *= self.gain
            else:
                samples *= self.gain

            # Linear up to 0.8, then a smooth knee that approaches full scale.
            np.abs(samples, out=magnitude)
            np.subtract(magnitude, 0.8, out=magnitude)
            np.maximum(magnitude, 0.0, out=magnitude)
            np.abs(samples, out=self.ramp[:size])
            np.subtract(self.ramp[:size], magnitude, out=self.ramp[:size])
            magnitude *= 5.0
            np.tanh(magnitude, out=magnitude)
            magnitude *= 0.2
            magnitude += self.ramp[:size]
            np.clip(magnitude, 0.0, 1.0, out=magnitude)
            np.copysign(magnitude, samples, out=samples)
            outdata[start:start + size] = samples[:, None]

        self.peak = min(1.0, peak)
