"""
Checks for JOEL's name on this computer, before any sound is sent to a speech service.

While JOEL is only waiting for "Hey Joel", every phrase the microphone picks up goes through a small
offline keyword model (sherpa-onnx, about 5 MB, in data/models/wake). Phrases without the name are dropped
here and never leave the computer. If the model can't run, nothing is sent: the reactor and typing still work.
"""
import re
import tempfile
from pathlib import Path

MODEL = Path(__file__).resolve().parent.parent / "data" / "models" / "wake"
THRESHOLD = 0.02  # lower = hears the name more easily, but also words that sound like it
BOOST = 1.5


def spell(name, tokens):
    """The wake word as the model's word pieces, longest first: "Joel" -> "▁JO EL"."""
    pieces = []
    for word in re.sub(r"[^A-Z' ]", " ", name.upper()).split():
        rest = "\u2581" + word
        while rest:
            size = next((n for n in range(len(rest), 0, -1) if rest[:n] in tokens), 0)
            if not size:
                return ""
            pieces.append(rest[:size])
            rest = rest[size:]
    return " ".join(pieces)


class NameCheck:
    def __init__(self):
        self.name = None
        self.spotter = None
        self.error = None
        self.tokens = set()

    def _load(self, name):
        self.name, self.spotter, self.error = name, None, None
        try:
            import sherpa_onnx
            if not self.tokens:
                lines = (MODEL / "tokens.txt").read_text(encoding="utf-8").splitlines()
                self.tokens = {line.rsplit(" ", 1)[0] for line in lines if line.strip()}
            spelled = spell(name, self.tokens)
            if not spelled:
                raise ValueError(f"the name check can't spell {name!r}: use a wake word in English letters")
            with tempfile.TemporaryDirectory() as folder:
                keywords = Path(folder) / "keywords.txt"
                keywords.write_text(f"{spelled}\n{spell('hey', self.tokens)} {spelled}\n", encoding="utf-8")
                self.spotter = sherpa_onnx.KeywordSpotter(
                    tokens=str(MODEL / "tokens.txt"), encoder=str(MODEL / "encoder.onnx"),
                    decoder=str(MODEL / "decoder.onnx"), joiner=str(MODEL / "joiner.onnx"),
                    keywords_file=str(keywords), keywords_score=BOOST, keywords_threshold=THRESHOLD,
                    max_active_paths=12, num_threads=1)
        except Exception as error:  # not installed, or a model file is missing
            self.error = error
            print(f"[wake] Name check unavailable, so nothing is sent until you click the reactor: {error}")

    def ready(self, name):
        """True if the check can run for this wake word (loads it the first time and after a change)."""
        if name != self.name:
            self._load(name)
        return self.spotter is not None

    def heard(self, raw, name):
        """True if `raw` (16 kHz, 16-bit mono) contains the wake word. False if the check can't run."""
        if not raw or not self.ready(name):
            return False
        import numpy as np
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        samples = samples / max(float(np.abs(samples).max()), 1e-4) * 0.5  # quiet voices count too
        try:
            stream = self.spotter.create_stream()
            stream.accept_waveform(16000, np.concatenate([np.zeros(3200, np.float32), samples,
                                                          np.zeros(12800, np.float32)]))
            while self.spotter.is_ready(stream):
                self.spotter.decode_stream(stream)
                if self.spotter.get_result(stream):
                    return True
        except Exception as error:
            print(f"[wake] Name check failed, so this wasn't sent anywhere: {error}")
        return False
