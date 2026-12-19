"""
Offline "Hey Joel" wake-word detection using the openWakeWord models (Apache-2.0), run directly
with onnxruntime. The three small models (~3.5 MB) are downloaded once from GitHub into data/wakeword.

Audio goes: 16 kHz samples -> melspectrogram model -> speech-embedding model -> "hey joel" model,
in 80 ms steps, exactly like openWakeWord's own streaming pipeline.
"""

import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data" / "wakeword"
RELEASE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
FILES = {"mel": "melspectrogram.onnx", "embed": "embedding_model.onnx", "wake": "wake_model.onnx"}
# Where each file comes from on GitHub. The wake model's name is fixed by openWakeWord and can't be changed.
REMOTE = {"wake_model.onnx": "hey_jarvis_v0.1.onnx"}
CHUNK = 1280  # 80 ms at 16 kHz


def download_models():
    DATA.mkdir(parents=True, exist_ok=True)
    for name in FILES.values():
        path = DATA / name
        if path.exists() and path.stat().st_size > 100_000:
            continue
        tmp = path.with_suffix(".part")
        request = urllib.request.Request(RELEASE + REMOTE.get(name, name), headers={"User-Agent": "JOEL-assistant"})
        with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as out:
            out.write(response.read())
        tmp.replace(path)
    return {key: DATA / name for key, name in FILES.items()}


class WakeWordModel:
    """Streaming detector. Feed 16 kHz int16 audio with process(); it returns the latest score."""

    def __init__(self, paths):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        provider = ["CPUExecutionProvider"]
        self.mel = ort.InferenceSession(str(paths["mel"]), options, providers=provider)
        self.embed = ort.InferenceSession(str(paths["embed"]), options, providers=provider)
        self.wake = ort.InferenceSession(str(paths["wake"]), options, providers=provider)
        self.wake_input = self.wake.get_inputs()[0].name
        self.reset()

    def reset(self):
        self.raw = deque(maxlen=16000 * 10)
        self.pending = 0
        self.melspec = np.ones((76, 32), dtype=np.float32)
        silence = np.zeros(16000 * 4, dtype=np.int16)
        spec = self._melspectrogram(silence)
        windows = [spec[i:i + 76] for i in range(0, spec.shape[0] - 75, 8)]
        self.features = self.embed.run(None, {"input_1": np.array(windows, dtype=np.float32)[..., None]})[0] \
            .reshape(len(windows), 96)
        self.features = self.features[-120:]

    def _melspectrogram(self, samples):
        out = self.mel.run(None, {"input": samples.astype(np.float32)[None, :]})[0]
        return np.squeeze(out).reshape(-1, 32) / 10 + 2

    def process(self, samples):
        """Add audio (int16 16 kHz). Returns the highest wake score from the new 80 ms steps (0..1)."""
        self.raw.extend(samples.tolist())
        self.pending += len(samples)
        best = 0.0
        while self.pending >= CHUNK:
            steps = self.pending // CHUNK
            used = steps * CHUNK
            leftover = self.pending - used  # newest samples that don't fill an 80 ms step yet - keep for next time
            audio = np.fromiter(self.raw, dtype=np.int16, count=len(self.raw))
            if leftover:
                audio = audio[:-leftover]
            # Only the audio being processed now (+3 frames of context). Including the leftover here made
            # steps overlap and shift in time, which garbled the features and kept scores far too low.
            recent = audio[-(used + 160 * 3):]
            self.melspec = np.vstack([self.melspec, self._melspectrogram(recent)])[-970:]
            for i in range(steps - 1, -1, -1):
                end = len(self.melspec) - 8 * i
                window = self.melspec[end - 76:end]
                if window.shape[0] == 76:
                    vec = self.embed.run(None, {"input_1": window[None, :, :, None].astype(np.float32)})[0]
                    self.features = np.vstack([self.features, vec.reshape(1, 96)])[-120:]
                    score = float(self.wake.run(None, {self.wake_input: self.features[-16:][None].astype(np.float32)})[0]
                                  .reshape(-1)[0])
                    best = max(best, score)
            self.pending -= used
        return best


class Resampler:
    """Streaming int16 -> 16 kHz converter. Carries leftover samples between blocks so no audio is
    dropped or time-shifted at block edges (e.g. 1024-sample blocks at 48 kHz don't divide by 3)."""

    def __init__(self):
        self.rate = None
        self.carry = np.zeros(0, dtype=np.float32)
        self.offset = 0.0

    def __call__(self, samples, rate):
        if rate == 16000:
            return samples
        if rate != self.rate:
            self.rate, self.carry, self.offset = rate, np.zeros(0, dtype=np.float32), 0.0
        data = np.concatenate([self.carry, samples.astype(np.float32)])
        step = rate / 16000
        if rate % 16000 == 0:  # e.g. 48 kHz: average each group of samples
            factor = rate // 16000
            usable = len(data) // factor * factor
            out = data[:usable].reshape(-1, factor).mean(axis=1)
            self.carry = data[usable:]
        else:
            positions = np.arange(self.offset, len(data) - 1, step)
            out = np.interp(positions, np.arange(len(data)), data)
            nxt = positions[-1] + step if len(positions) else self.offset
            keep = int(nxt)
            self.carry, self.offset = data[keep:], nxt - keep
        return np.clip(out, -32768, 32767).astype(np.int16)


def to_16k(samples, rate):
    """One-off resample to 16 kHz (kept for anything else that imports it)."""
    return Resampler()(samples, rate)


class WakeWordListener:
    """Runs the detector on a background thread fed with live microphone audio."""

    def __init__(self, threshold=0.5, on_wake=None, is_muted=None):
        self.threshold = threshold
        self.on_wake = on_wake
        self.is_muted = is_muted or (lambda: False)
        self.queue = deque(maxlen=400)
        self.ready = threading.Event()
        self.cond = threading.Condition()
        self.model = None
        self.error = None
        self.cooldown_until = 0.0
        self.last_score = 0.0
        self.resample = Resampler()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def feed(self, samples, rate, position):
        """Called from the microphone thread with each block (int16 numpy array)."""
        with self.cond:
            self.queue.append((samples, rate, position))
            self.cond.notify()

    def _run(self):
        try:
            self.model = WakeWordModel(download_models())
            self.ready.set()
        except Exception as error:
            self.error = error
            self.ready.set()
            return
        while True:
            with self.cond:
                while not self.queue:
                    self.cond.wait()
                samples, rate, position = self.queue.popleft()
            try:
                score = self.model.process(self.resample(samples, rate))
            except Exception as error:
                print(f"[wake] {error}")
                continue
            self.last_score = score
            now = time.time()
            if score >= self.threshold and now >= self.cooldown_until and not self.is_muted():
                self.cooldown_until = now + 1.5
                if self.on_wake:
                    self.on_wake(score, position)
