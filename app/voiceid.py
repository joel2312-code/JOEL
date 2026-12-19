"""
JOEL voice recognition: learns what people sound like and recognises who is speaking.

Uses the Wespeaker ResNet34 speaker model (downloaded once, ~27 MB) through onnxruntime, which is
already installed with the offline speech recognition. If that isn't available, a simpler built-in
voice fingerprint is used instead (less accurate).

Voices are stored as numbers (not recordings) in data/voices.json.
"""

import json
import os
import threading
import time
from pathlib import Path

import numpy as np

import config

DATA = Path(__file__).resolve().parent.parent / "data"
DATA.mkdir(exist_ok=True)
VOICES_FILE = DATA / "voices.json"
MODEL_REPO = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
MODEL_FILE = "voxceleb_resnet34_LM.onnx"
RATE = 16000


# ================================================================================ FEATURES
def _mel_filterbank(bins=80, fft=512, rate=RATE, low=20.0, high=None):
    high = high or rate / 2
    mel = lambda f: 1127.0 * np.log(1.0 + f / 700.0)  # noqa: E731
    mel_points = np.linspace(mel(low), mel(high), bins + 2)
    fft_freqs = np.linspace(0, rate / 2, fft // 2 + 1)
    fft_mels = mel(fft_freqs)
    bank = np.zeros((bins, fft // 2 + 1))
    for i in range(bins):
        left, centre, right = mel_points[i], mel_points[i + 1], mel_points[i + 2]
        rising = (fft_mels - left) / (centre - left)
        falling = (right - fft_mels) / (right - centre)
        bank[i] = np.maximum(0, np.minimum(rising, falling))
    return bank


_BANK = _mel_filterbank()
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85  # Kaldi "povey" window


def fbank(samples):
    """Kaldi-style 80-dim log mel filterbank (25 ms frames, 10 ms hop), mean-normalised."""
    x = samples.astype(np.float64)
    if len(x) < 400:
        return None
    count = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(count)[:, None]]
    frames = frames - frames.mean(axis=1, keepdims=True)
    emphasised = frames.copy()
    emphasised[:, 1:] -= 0.97 * frames[:, :-1]
    emphasised[:, 0] -= 0.97 * frames[:, 0]
    power = np.abs(np.fft.rfft(emphasised * _WINDOW, n=512)) ** 2
    feats = np.log(np.maximum(power @ _BANK.T, 1.19e-7))
    return feats - feats.mean(axis=0)


def _speech_only(samples):
    """Drop silent stretches so the fingerprint is about the voice, not the room."""
    frame = 320
    if len(samples) < frame * 5:
        return samples
    usable = len(samples) // frame * frame
    blocks = samples[:usable].reshape(-1, frame).astype(np.float64)
    energy = np.sqrt((blocks ** 2).mean(axis=1))
    keep = energy > max(np.percentile(energy, 30), energy.max() * 0.05)
    return blocks[keep].reshape(-1) if keep.sum() >= 10 else samples


# ================================================================================== MODEL
class VoiceID:
    def __init__(self):
        self.session = None
        self.method = "loading"
        self.lock = threading.Lock()
        self.voices = self._load()
        self.last = (None, 0.0)  # (name, score) of the most recent speaker

    # ----------------------------------------------------------------------------- setup
    def load_model(self):
        """Download (first time) and load the speaker model. Safe to call in a background thread."""
        try:
            import onnxruntime as ort
            from huggingface_hub import hf_hub_download
            path = hf_hub_download(MODEL_REPO, MODEL_FILE)
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            session = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
            self.session = session
            self.input_name = session.get_inputs()[0].name
            test = self._embed_model(np.random.default_rng(0).normal(0, 3000, RATE * 2).astype(np.int16))
            self.method = "wespeaker"
            print(f"[voiceid] Speaker model ready ({len(test)}-dim voice prints).")
        except Exception as error:
            self.session = None
            self.method = "basic"
            print(f"[voiceid] Speaker model unavailable ({error}); using the basic voice matcher.")
        self._check_profiles()

    def _check_profiles(self):
        stale = [name for name, v in self.voices.items() if v.get("method") != self.method]
        if stale:
            print(f"[voiceid] Voices learned with a different matcher need re-learning: {', '.join(stale)}")

    # -------------------------------------------------------------------------- embeddings
    def _embed_model(self, samples):
        feats = fbank(samples)
        if feats is None:
            return None
        out = self.session.run(None, {self.input_name: feats[None].astype(np.float32)})[0]
        vec = np.asarray(out).reshape(-1)
        return vec / (np.linalg.norm(vec) + 1e-9)

    @staticmethod
    def _embed_basic(samples):
        feats = fbank(samples)
        if feats is None or len(feats) < 20:
            return None
        n = feats.shape[1]
        dct = np.cos(np.pi / n * (np.arange(n)[:, None] + 0.5) * np.arange(1, 21)[None, :])
        ceps = feats @ dct
        vec = np.concatenate([ceps.std(axis=0), np.abs(np.diff(ceps, axis=0)).mean(axis=0)])
        vec = vec - vec.mean()
        return vec / (np.linalg.norm(vec) + 1e-9)

    def embed(self, raw16k):
        """Voice print from 16 kHz 16-bit mono audio bytes (None if too short)."""
        samples = np.frombuffer(raw16k, dtype=np.int16)
        if len(samples) < RATE * 0.8:
            return None
        samples = _speech_only(samples)
        if len(samples) < RATE * 0.6:
            return None
        with self.lock:
            if self.session is not None:
                return self._embed_model(samples)
        return self._embed_basic(samples)

    # ---------------------------------------------------------------------------- voices
    def _load(self):
        try:
            return json.loads(VOICES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self):
        tmp = VOICES_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.voices), encoding="utf-8")
        os.replace(tmp, VOICES_FILE)

    @property
    def threshold(self):
        return config.VOICE_MATCH_THRESHOLD if self.method == "wespeaker" else 0.92

    def enroll(self, name, samples):
        """Learn a voice from a list of recordings (16 kHz bytes)."""
        prints = [p for p in (self.embed(s) for s in samples) if p is not None]
        if len(prints) < 2:
            return False
        mean = np.mean(prints, axis=0)
        mean = mean / (np.linalg.norm(mean) + 1e-9)
        key = name.strip().lower()
        self.voices[key] = {"name": name.strip(), "print": mean.round(5).tolist(), "method": self.method,
                            "samples": len(prints), "learned": time.strftime("%Y-%m-%d")}
        self._save()
        return True

    def forget(self, name):
        key = name.strip().lower()
        if key in ("all", "everyone", "everything"):
            count = len(self.voices)
            self.voices = {}
            self._save()
            return count
        if key in self.voices:
            del self.voices[key]
            self._save()
            return 1
        return 0

    def known(self):
        return [v["name"] for v in self.voices.values() if v.get("method") == self.method]

    def identify(self, raw16k):
        """Return (name or None, similarity). Name is None when the voice isn't recognised."""
        candidates = {k: v for k, v in self.voices.items() if v.get("method") == self.method}
        if not candidates:
            self.last = (None, 0.0)
            return self.last
        vec = self.embed(raw16k)
        if vec is None:
            return self.last  # too short to tell; assume the same person as last time
        best, score = None, -1.0
        for v in candidates.values():
            ref = np.asarray(v["print"])
            if ref.shape != vec.shape:
                continue
            similarity = float(np.dot(vec, ref))
            if similarity > score:
                best, score = v["name"], similarity
        self.last = (best if score >= self.threshold else None, score)
        return self.last
