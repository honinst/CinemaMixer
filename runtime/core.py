"""CPU benchmark kernel for audiojs/mrx. Input is already levelled, 44.1 kHz."""

from time import perf_counter

import numpy as np
import onnxruntime as ort


_NFFT = (1024, 2048, 8192)
_HOP = 256
_BLOCK = 96  # limit FFT scratch space, independent of the model's context
_PAD = max(_NFFT) // 2
_WINDOW = {
    n: np.hanning(n + 1)[:-1].astype(np.float32)  # periodic Hann
    for n in _NFFT
}


def load_model(path, threads):
    """Use only the CPU execution provider. A zero thread count selects ORT defaults."""
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = int(threads)
    opts.inter_op_num_threads = 1
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(path), sess_options=opts,
                                providers=["CPUExecutionProvider"])


def _spectra(padded, n, count):
    """Yield [channel, frame, bin] blocks. All resolutions share frame centres."""
    w = _WINDOW[n]
    offset = _PAD - n // 2
    region = padded[:, offset:offset + (count - 1) * _HOP + n]
    frames = np.lib.stride_tricks.sliding_window_view(region, n, axis=-1)[:, ::_HOP]
    for start in range(0, count, _BLOCK):
        sl = slice(start, min(start + _BLOCK, count))
        spectrum = np.fft.rfft(frames[:, sl] * w, axis=-1, norm="ortho")
        yield sl, spectrum.astype(np.complex64, copy=False)


def _magnitudes(padded, count):
    inputs = {}
    for n in _NFFT:
        mag = np.empty((padded.shape[0], n // 2 + 1, count), np.float32)
        for sl, spec in _spectra(padded, n, count):
            mag[:, :, sl] = np.abs(spec).swapaxes(1, 2)
        inputs[f"mag_{n}"] = mag
    return inputs


def _inverse_window_sum(n, count, length):
    """Exact finite overlap normalization, including both centred boundary frames."""
    k = n // _HOP
    square = np.square(_WINDOW[n].astype(np.float64)).reshape(k, _HOP)
    prefix = np.zeros((k + 1, _HOP), np.float64)
    np.cumsum(square, axis=0, out=prefix[1:])
    # At hop b, offsets max(0,b+1-count) through min(k-1,b) contribute.
    blocks = np.arange(n // 2 // _HOP, n // 2 // _HOP + (length + _HOP - 1) // _HOP)
    denom = prefix[np.minimum(k, blocks + 1)] - prefix[np.maximum(0, blocks + 1 - count)]
    return np.reciprocal(denom.reshape(-1)[:length]).astype(np.float32)


def _synthesize(padded, count, length, masks):
    """Consume masks in FFT order. Recompute complex spectra to keep peak RAM low."""
    channels = padded.shape[0]
    out = np.zeros((3, channels, length), np.float32)
    for n in _NFFT:
        mask = masks.pop(0)
        expected = (channels, 3, n // 2 + 1, count)
        if mask.shape != expected:
            raise ValueError(f"mask_{n} expected {expected}, got {mask.shape}")
        acc = np.zeros((3, channels, (count - 1) * _HOP + n), np.float32)
        stride = n // _HOP
        for sl, spec in _spectra(padded, n, count):
            tmp = np.empty_like(spec)
            for s in range(3):
                np.multiply(spec, mask[:, s, :, sl].swapaxes(1, 2), out=tmp)
                frames = np.fft.irfft(tmp, n=n, axis=-1, norm="ortho")
                frames *= _WINDOW[n]
                # Every stride-th frame is disjoint. Add each phase as one span.
                for phase in range(min(stride, frames.shape[1])):
                    segment = frames[:, phase::stride].reshape(channels, -1)
                    pos = (sl.start + phase) * _HOP
                    acc[s, :, pos:pos + segment.shape[1]] += segment
        cropped = acc[:, :, n // 2:n // 2 + length]
        cropped *= _inverse_window_sum(n, count, length)
        out += cropped  # MRX sums the three iSTFTs, without averaging.
        del cropped, acc, mask
    return out


def separate(session, x):
    """Return float32 [music/speech/sfx, channel, sample] and elapsed seconds per stage."""
    t0 = perf_counter()
    x = np.asarray(x, dtype=np.float32)
    if x.ndim != 2 or x.shape[0] != 2 or x.shape[1] <= _PAD:
        raise ValueError("Expected stereo [2, samples] with more than 4096 samples")
    length = x.shape[1]
    count = 1 + length // _HOP
    padded = np.pad(x, ((0, 0), (_PAD, _PAD)), mode="reflect")
    inputs = _magnitudes(padded, count)
    t1 = perf_counter()
    masks = session.run([f"mask_{n}" for n in _NFFT], inputs)
    t2 = perf_counter()
    del inputs
    out = _synthesize(padded, count, length, masks)
    t3 = perf_counter()
    return out, {"stft": t1 - t0, "onnx": t2 - t1, "istft": t3 - t2}


def test_identity():
    """Return worst absolute error. Each output gets one unit mask and two zeros."""
    class IdentityMasks:
        def run(self, names, inputs):
            result = []
            for s, name in enumerate(names):
                b, f, t = inputs[name.replace("mask_", "mag_")].shape
                m = np.zeros((b, 3, f, t), np.float32)
                m[:, s] = 1.0
                result.append(m)
            return result

    rng = np.random.default_rng(741)
    x = rng.uniform(-1, 1, size=(2, 44117)).astype(np.float32)
    y, _ = separate(IdentityMasks(), x)
    return float(np.max(np.abs(y - x[None, :, :])))
