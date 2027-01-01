"""
JOEL's ears and voice: text-to-speech (Voice), the microphone (Ears, SoundDeviceMicrophone, AudioBuffer,
LevelMeter) and the helpers that clean up what Whisper heard.

Moved out of joel.py so the audio code can be read and tested on its own. joel.py imports what it needs from here.
"""

import collections
import json
import math
import os
import platform
import queue
import re
import subprocess
import threading
import time
import uuid
import urllib.error
import urllib.request
from pathlib import Path

import speech_recognition as sr

import config
import errlog
import features
import macos

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
SYSTEM = platform.system()

from namecheck import NameCheck
from brain import groq_models, pick_speech_model

# =============================================================================== VOICE
class Voice:
    """Speaks text aloud. All speech runs on one dedicated thread so it never overlaps."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.engine = None
        self.mac_voice = None
        self.neural_paused_until = 0.0
        self.interrupt = threading.Event()
        self.speaking = False
        self.playing = False  # True only while sound is actually coming out
        self.first_sound = None
        threading.Thread(target=self._worker, daemon=True).start()

    def say(self, text, wait=True, voice=None):
        done = threading.Event()
        self.jobs.put((text, done, voice))
        if wait:
            done.wait()

    def wait_until_done(self):
        """Wait until everything queued has been spoken (or interrupted)."""
        done = threading.Event()
        self.jobs.put((None, done, None))
        done.wait()

    def warm_up(self, phrases):
        """Prepare common phrases in the background so they play instantly."""
        def work():
            for phrase in phrases:
                try:
                    self._synthesise(self._speakable(phrase), 0)
                except Exception as _err:
                    errlog.note('audio.Voice.warm_up.work', _err)
                    return
        if config.VOICE_ENGINE == "neural":
            threading.Thread(target=work, daemon=True).start()

    def stop_speaking(self):
        """Cut JOEL off mid-sentence (Esc, clicking the reactor, or the user talking over him)."""
        if self.speaking or not self.jobs.empty():
            self.interrupt.set()
            while not self.jobs.empty():  # drop anything else he was about to say
                try:
                    _text, done, _voice = self.jobs.get_nowait()
                    done.set()
                except queue.Empty:
                    break

    def _setup(self):
        if SYSTEM == "Darwin":
            # macOS: use the built-in `say` command, which is reliable and high quality.
            try:
                listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
                lines = listing.lower().splitlines()
                for hint in config.PREFERRED_VOICES:
                    for original, lowered in zip(listing.splitlines(), lines):
                        if hint in lowered:
                            self.mac_voice = re.split(r"\s{2,}", original.strip())[0]
                            return
            except Exception as _err:
                errlog.note('joel.Voice._setup', _err)
            return
        import pyttsx3
        self.engine = pyttsx3.init()
        self.engine.setProperty("rate", config.VOICE_RATE)
        voices = self.engine.getProperty("voices") or []
        for hint in config.PREFERRED_VOICES:
            for v in voices:
                description = f"{v.name} {v.id} {getattr(v, 'languages', '')}".lower()
                if hint in description:
                    self.engine.setProperty("voice", v.id)
                    return

    # ------------------------------------------------------------ neural voice
    @staticmethod
    def _speakable(text):
        """Tidy text so the voice reads it naturally."""
        replacements = {"°C": " degrees", "°F": " degrees Fahrenheit", "°": " degrees",
                        "%": " percent", "km/h": " kilometres per hour", "&": " and ",
                        "—": ", ", "–": ", ", "*": "", "#": ""}
        for old, new in replacements.items():
            text = text.replace(old, new)
        return re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s+", " ", text)).strip()

    @staticmethod
    def _chunks(text):
        """Split into sentence-sized pieces so JOEL can start talking straight away."""
        sentences = [x.strip() for x in re.split(r"(?<=[.!?;])\s+", text) if x.strip()]
        chunks, current = [], ""
        for sentence in sentences:
            if current and len(current) + len(sentence) > 160:
                chunks.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
            if not chunks and len(current) >= 25:  # make the first piece short = quick start
                chunks.append(current)
                current = ""
        if current:
            chunks.append(current)
        return chunks or [text]

    def _synthesise(self, text, index, voice=None):
        import asyncio
        import hashlib
        import tempfile
        import edge_tts
        voice = voice or config.NEURAL_VOICE
        pitch = getattr(config, "NEURAL_PITCH", "+0Hz") if voice == config.NEURAL_VOICE else "+0Hz"
        rate, volume = config.NEURAL_RATE, "+0%"
        if features.is_quiet_time():  # late at night: softer and a little slower
            rate, volume = "-5%", config.QUIET_VOLUME
        cached = None
        if len(text) <= 80:  # short, common phrases are saved so they play instantly next time
            key = hashlib.sha1(f"{voice}|{rate}|{pitch}|{volume}|{text}".encode()).hexdigest()
            cached = BASE / "data" / "tts_cache" / f"{key}.mp3"
            if cached.exists() and cached.stat().st_size > 0:
                return cached
            cached.parent.mkdir(parents=True, exist_ok=True)
        path = cached or Path(tempfile.gettempdir()) / f"joel_voice_{os.getpid()}_{index % 4}.mp3"

        async def run():
            await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume).save(str(path))

        asyncio.run(run())
        return path

    def _play(self, path):
        if SYSTEM == "Windows":
            import ctypes
            mci = ctypes.windll.winmm.mciSendStringW
            mci("close joel_voice", None, 0, None)
            error = mci(f'open "{path}" type mpegvideo alias joel_voice', None, 0, None)
            if error:
                raise RuntimeError(f"could not play audio (MCI error {error})")
            mci("play joel_voice", None, 0, None)
            self.playing = True
            self.first_sound = self.first_sound or time.time()
            status = ctypes.create_unicode_buffer(64)
            while True:  # poll so speech can be interrupted
                mci("status joel_voice mode", status, 64, None)
                if status.value != "playing":
                    break
                if self.interrupt.is_set():
                    mci("stop joel_voice", None, 0, None)
                    break
                time.sleep(0.03)
            self.playing = False
            mci("close joel_voice", None, 0, None)
        elif SYSTEM == "Darwin":
            player = subprocess.Popen(["afplay", str(path)])
            self.playing = True
            while player.poll() is None:
                if self.interrupt.is_set():
                    player.terminate()
                    break
                time.sleep(0.03)
            self.playing = False
        else:
            if subprocess.run(["mpg123", "-q", str(path)]).returncode != 0:
                raise RuntimeError("mpg123 not installed")

    # ------------------------------------------------------------ streaming playback (faster start)
    def _tts_settings(self, voice=None):
        voice = voice or config.NEURAL_VOICE
        pitch = getattr(config, "NEURAL_PITCH", "+0Hz") if voice == config.NEURAL_VOICE else "+0Hz"
        rate, volume = config.NEURAL_RATE, "+0%"
        if features.is_quiet_time():
            rate, volume = "-5%", config.QUIET_VOLUME
        return voice, rate, pitch, volume

    def _cache_path(self, text, voice=None):
        import hashlib
        if len(text) > 80:
            return None
        voice, rate, pitch, volume = self._tts_settings(voice)
        key = hashlib.sha1(f"{voice}|{rate}|{pitch}|{volume}|{text}".encode()).hexdigest()
        return BASE / "data" / "tts_cache" / f"{key}.mp3"

    def _fetch_audio(self, text, voice=None):
        """Start downloading speech in the background. Returns a queue of MP3 byte chunks
        (ends with None, or an exception if it failed)."""
        chunks = queue.Queue()
        cached = self._cache_path(text, voice)
        if cached is not None and cached.exists() and cached.stat().st_size > 0:
            chunks.put(cached.read_bytes())
            chunks.put(None)
            return chunks

        def work():
            import asyncio
            import edge_tts
            name, rate, pitch, volume = self._tts_settings(voice)
            got = bytearray()

            async def run():
                communicate = edge_tts.Communicate(text, name, rate=rate, pitch=pitch, volume=volume)
                async for part in communicate.stream():
                    if part.get("type") == "audio" and part.get("data"):
                        got.extend(part["data"])
                        chunks.put(part["data"])
            try:
                asyncio.run(run())
                if not got:
                    raise RuntimeError("no audio received")
                if cached is not None:  # short, common phrases play instantly next time
                    cached.parent.mkdir(parents=True, exist_ok=True)
                    cached.write_bytes(bytes(got))
                chunks.put(None)
            except Exception as error:
                chunks.put(error)
        threading.Thread(target=work, daemon=True).start()
        return chunks

    def _play_stream(self, chunks):
        """Play MP3 audio while it's still arriving (instead of waiting for the whole file)."""
        import miniaudio
        import numpy as np
        import sounddevice
        rate, margin = 24000, 2304  # hold back two MP3 frames until more audio arrives
        data, played, finished, started = bytearray(), 0, False, False
        with sounddevice.OutputStream(samplerate=rate, channels=1, dtype="int16") as out:
            while not self.interrupt.is_set():
                try:
                    item = chunks.get(timeout=0.05 if started else 15)
                except queue.Empty:
                    if not started:
                        raise RuntimeError("the voice service didn't answer")
                    item = b""
                if isinstance(item, Exception):
                    if not started:
                        raise item
                    finished = True  # play what we have
                elif item is None:
                    finished = True
                else:
                    data.extend(item)
                while not chunks.empty() and not finished:  # take everything that's waiting
                    extra = chunks.get_nowait()
                    if extra is None or isinstance(extra, Exception):
                        finished = True
                    else:
                        data.extend(extra)
                if len(data) < 1500 and not finished:
                    continue
                try:
                    samples = np.asarray(miniaudio.decode(bytes(data), output_format=miniaudio.SampleFormat.SIGNED16,
                                                          nchannels=1, sample_rate=rate).samples, dtype=np.int16)
                except miniaudio.DecodeError:
                    if finished:
                        raise
                    continue
                upto = len(samples) if finished else max(0, len(samples) - margin)
                if upto > played:
                    if not started:
                        started = self._stream_started = True
                        self.playing = True
                        self.first_sound = self.first_sound or time.time()
                    for begin in range(played, upto, 2400):  # 0.1 s at a time, so he can be interrupted
                        if self.interrupt.is_set():
                            break
                        out.write(samples[begin:min(upto, begin + 2400)])
                    played = upto
                if finished:
                    break
            if self.interrupt.is_set():
                out.abort()
        self.playing = False

    def _neural_speak(self, text, voice=None):
        """Microsoft neural voice (edge-tts). Plays while downloading, and fetches the next
        sentence while this one plays. Falls back to the older save-then-play method."""
        if getattr(self, "streaming_ok", True):
            self._stream_started = False
            try:
                import miniaudio  # noqa: F401
                chunks = self._chunks(text)
                upcoming = self._fetch_audio(chunks[0], voice)
                for index in range(len(chunks)):
                    current = upcoming
                    if index + 1 < len(chunks):
                        upcoming = self._fetch_audio(chunks[index + 1], voice)
                    self._play_stream(current)
                    if self.interrupt.is_set():
                        break
                return
            except ImportError:
                self.streaming_ok = False
                print(f"[voice] Faster voice needs the 'miniaudio' package (run {macos.script_name('update_joel')}) "
                      "- using the older player.")
            except Exception as error:
                if self._stream_started:  # already talking: don't start the sentence again
                    raise
                print(f"[voice] Streaming voice failed ({error}) - using the older player.")
        from concurrent.futures import ThreadPoolExecutor
        chunks = self._chunks(text)
        with ThreadPoolExecutor(max_workers=1) as pool:
            upcoming = pool.submit(self._synthesise, chunks[0], 0, voice)
            for index in range(len(chunks)):
                path = upcoming.result()
                if index + 1 < len(chunks):
                    upcoming = pool.submit(self._synthesise, chunks[index + 1], index + 1, voice)
                self._play(path)
                if self.interrupt.is_set():
                    break

    def _system_speak(self, text):
        """Offline fallback: the computer's built-in voices."""
        if SYSTEM == "Darwin":
            command = ["say", "-r", str(config.MAC_RATE)]
            if self.mac_voice:
                command += ["-v", self.mac_voice]
            subprocess.run(command + [text])
            return
        if self.engine is None:
            self._setup()
        self.engine.say(text)
        self.engine.runAndWait()

    def _speak(self, text, voice=None):
        text = self._speakable(text)
        if (config.VOICE_ENGINE == "neural" or voice) and time.time() >= self.neural_paused_until:
            try:
                self._neural_speak(text, voice)
                return
            except Exception as error:
                print(f"[voice] Neural voice unavailable ({error}) - using the built-in voice.")
                self.neural_paused_until = time.time() + 120
        self._system_speak(text)

    def _worker(self):
        if config.VOICE_ENGINE != "neural":
            try:
                self._setup()
            except Exception as error:
                print(f"[voice] Could not start text-to-speech: {error}")
        while True:
            text, done, voice = self.jobs.get()
            if text is None:  # wait_until_done marker
                done.set()
                continue
            if done.is_set():  # cancelled by an interruption
                continue
            if getattr(self, "muted", False):  # voice switched off in the HUD menu: replies are shown only
                done.set()
                continue
            self.interrupt.clear()
            self.speaking = True
            try:
                self._speak(text, voice)
            except Exception as error:
                print(f"[voice] {error}")
            finally:
                self.speaking = False
                done.set()


# ================================================================================ EARS
class AudioBuffer:
    """Thread-safe buffer of recent microphone audio (bytes), with absolute positions so the
    wake-word detector can say exactly where "Hey Joel" ended."""

    def __init__(self, max_bytes):
        self.cond = threading.Condition()
        self.data = bytearray()
        self.start = 0  # absolute position of data[0]
        self.max_bytes = max_bytes

    @property
    def end(self):
        return self.start + len(self.data)

    def append(self, chunk):
        with self.cond:
            self.data += chunk
            if len(self.data) > self.max_bytes:
                cut = len(self.data) - self.max_bytes
                del self.data[:cut]
                self.start += cut
            self.cond.notify_all()
            return self.start + len(self.data)

    def read(self, size, timeout=5.0):
        with self.cond:
            deadline = time.time() + timeout
            while len(self.data) < size:
                left = deadline - time.time()
                if left <= 0:
                    break
                self.cond.wait(left)
            size = min(size, len(self.data))
            chunk = bytes(self.data[:size])
            del self.data[:size]
            self.start += size
            return chunk

    def clear(self):
        with self.cond:
            self.start += len(self.data)
            self.data.clear()

    def trim_before(self, position):
        with self.cond:
            cut = max(0, min(position - self.start, len(self.data)))
            del self.data[:cut]
            self.start += cut


class _SoundDeviceStream:
    def __init__(self, buffer, width):
        self.buffer = buffer
        self.width = width

    def read(self, size):
        chunk = self.buffer.read(size * self.width)
        return chunk + b"\x00" * (size * self.width - len(chunk))  # pad if the mic stalls


class SoundDeviceMicrophone(sr.AudioSource):
    """The microphone, open the whole time JOEL runs. A background callback copies every block
    into a buffer (for speech recognition) and to the wake-word detector."""

    def __init__(self, device_index=None, chunk_size=1024):
        import sounddevice
        self._sd = sounddevice
        self.device = device_index
        try:  # 16 kHz is what the wake-word and speech models want; most Windows mics accept it
            sounddevice.check_input_settings(device=device_index, samplerate=16000, channels=1, dtype="int16")
            self.SAMPLE_RATE = 16000
        except Exception as _err:
            errlog.note('audio.SoundDeviceMicrophone.__init__', _err)
            self.SAMPLE_RATE = int(sounddevice.query_devices(device_index, "input")["default_samplerate"])
        self.SAMPLE_WIDTH = 2  # 16-bit audio
        self.CHUNK = chunk_size
        self.buffer = AudioBuffer(self.SAMPLE_RATE * 2 * 15)  # last 15 seconds
        self.stream = None
        self._raw = None
        self.listeners = []  # e.g. the wake-word detector

    def _callback(self, indata, frames, time_info, status):
        chunk = bytes(indata)
        position = self.buffer.append(chunk)
        if self.listeners:
            import numpy as np
            samples = np.frombuffer(chunk, dtype=np.int16).copy()
            for listener in self.listeners:
                listener.feed(samples, self.SAMPLE_RATE, position)

    def open(self):
        if self._raw is None:
            self._raw = self._sd.RawInputStream(
                samplerate=self.SAMPLE_RATE, blocksize=self.CHUNK, device=self.device,
                channels=1, dtype="int16", callback=self._callback,
            )
            self._raw.start()
            self.stream = _SoundDeviceStream(self.buffer, self.SAMPLE_WIDTH)
        return self

    def flush(self):
        """Throw away audio that piled up while JOEL was busy (including his own voice)."""
        self.buffer.clear()

    def read_block(self, frames):
        return self.buffer.read(frames * self.SAMPLE_WIDTH)

    def close(self):
        if self._raw is not None:
            try:
                self._raw.stop()
                self._raw.close()
            finally:
                self._raw = None
                self.stream = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc_value, traceback):
        pass  # stays open; close() on shutdown


class LevelMeter:
    """Turns live microphone audio into a 0..1 loudness for the HUD's reactor and waveform (~20 times a second)."""

    def __init__(self, emit):
        self.emit = emit
        self.peak = 0.0
        self.next_send = 0.0

    def feed(self, samples, rate, position):
        import numpy as np
        loudness = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) if len(samples) else 0.0
        # ~80 (quiet room) -> 0, ~4000 (talking close to the mic) -> 1, on a log scale like our ears
        level = max(0.0, min(1.0, (math.log10(loudness + 1) - 1.9) / 1.7))
        self.peak = max(self.peak, level)
        now = time.time()
        if now >= self.next_send:
            self.emit("level", round(self.peak, 3))
            self.peak, self.next_send = 0.0, now + 0.05


def rms(data):
    """Loudness of 16-bit audio, in the same units SpeechRecognition uses."""
    try:
        import numpy as np
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float64)
        return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
    except ImportError:
        import array
        samples = array.array("h", data)
        return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0


def open_microphone():
    try:
        return SoundDeviceMicrophone(config.MIC_INDEX)
    except ImportError:
        return sr.Microphone(device_index=config.MIC_INDEX)  # pyaudio fallback
    except Exception as error:
        raise OSError(f"No usable microphone found: {error}")


class Ears:
    """Listens to the microphone and turns speech into text."""

    def __init__(self):
        self.recognizer = sr.Recognizer()
        self.recognizer.dynamic_energy_threshold = True
        self.profile = features.VoiceProfile()
        self.needs_flush = True
        self.on_audio = None
        self.name_check = NameCheck()
        self.heard_at = self.transcribed_at = 0.0
        self.ignored_noise = 0
        self._vad = None
        self._live_vad = None  # live speech detector that decides when you've finished talking
        self._apply_timing()
        self.whisper = None
        self.groq_paused_until = 0.0
        self.speech_model = None
        if config.SPEECH_ENGINE == "groq" and os.environ.get("GROQ_API_KEY", "").strip():
            self.speech_model = pick_speech_model()
            print(f"[ears] Using Groq speech model: {self.speech_model}")
        if config.USE_WHISPER:
            try:
                from faster_whisper import WhisperModel
                print("Loading offline speech recognition (first run downloads ~150 MB)...")
                self.whisper = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
                print("Offline speech recognition ready.")
            except ImportError:
                print("faster-whisper not installed - using Google speech recognition.")
            except Exception as error:
                print(f"Offline speech recognition unavailable ({error}) - using Google instead.")
        self.microphone = open_microphone()
        with self.microphone as source:
            print("Calibrating microphone - please stay quiet for a second...")
            self.recognizer.adjust_for_ambient_noise(source, duration=1.5)

    def _apply_timing(self):
        """How long a silence means 'I've finished speaking' - learned from the user."""
        pause = self.profile.pause
        self.recognizer.pause_threshold = pause
        self.recognizer.non_speaking_duration = min(0.4, pause)
        self.recognizer.phrase_threshold = 0.2

    def listen(self, timeout=None, prefix=b"", language="en", needs_name=None):
        """Wait for a phrase and return it as lowercase text ('' if nothing understood).
        `prefix` is audio already captured (the start of a sentence the user spoke over JOEL).
        `needs_name()` says whether JOEL is only waiting for his name: then a phrase without it is dropped here,
        before it could reach an online speech service."""
        self._apply_timing()
        with self.microphone as source:
            if self.needs_flush and hasattr(self.microphone, "flush"):
                self.microphone.flush()  # drop audio from while JOEL was talking/thinking
            self.needs_flush = False
            try:
                audio = self._capture(source, timeout=timeout, limit=15)
            except sr.WaitTimeoutError:
                if not prefix:
                    return ""
                audio = sr.AudioData(b"", source.SAMPLE_RATE, source.SAMPLE_WIDTH)
        if prefix:
            audio = sr.AudioData(prefix + audio.get_raw_data(), audio.sample_rate, audio.sample_width)
        self.last_audio = audio
        self.heard_at = time.time()
        if not prefix and not self.contains_speech(audio):
            self.ignored_noise += 1
            if self.ignored_noise in (1, 10, 50) or self.ignored_noise % 200 == 0:
                print(f"[ears] Ignored {self.ignored_noise} sound(s) that weren't speech.")
            return ""
        if needs_name and needs_name() and not self.name_check.heard(
                audio.get_raw_data(convert_rate=16000, convert_width=2), wake_name()):
            return ""
        if self.on_audio:
            self.on_audio(audio)  # e.g. start voice recognition while we transcribe
        self.language = language
        text = self._transcribe(audio)
        self.transcribed_at = time.time()
        return text

    def contains_speech(self, audio):
        """True if the recording really contains someone talking (not a bump, click, fan or silence)."""
        raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
        if len(raw) < 16000 * 2 * 0.2:
            return False
        try:
            import numpy as np
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if self._vad is None:
                from speech_detector import get_speech_timestamps, VadOptions
                self._vad = (get_speech_timestamps, VadOptions)
            get_speech_timestamps, VadOptions = self._vad
            chunks = get_speech_timestamps(samples, VadOptions(threshold=config.SPEECH_DETECTOR_THRESHOLD,
                                                               min_speech_duration_ms=150))
            speech = sum(c["end"] - c["start"] for c in chunks) / 16000
            return speech >= 0.25
        except ImportError:
            return True  # no detector available: let everything through as before
        except Exception as error:
            print(f"[ears] speech detector: {error}")
            return True

    def last_audio_16k(self):
        audio = getattr(self, "last_audio", None)
        return audio.get_raw_data(convert_rate=16000, convert_width=2) if audio is not None else b""

    def record(self, timeout=6, limit=8):
        """Record one phrase without transcribing it (for learning voices)."""
        self.recognizer.pause_threshold = max(1.0, self.profile.pause)
        self.recognizer.non_speaking_duration = 0.4
        with self.microphone as source:
            if hasattr(self.microphone, "flush"):
                self.microphone.flush()
            try:
                audio = self._capture(source, timeout=timeout, limit=limit, pause=max(1.0, self.profile.pause))
            except sr.WaitTimeoutError:
                return None
        return audio.get_raw_data(convert_rate=16000, convert_width=2)

    def _capture(self, source, timeout=None, limit=15, pause=None):
        """Record one phrase. Uses the live speech detector to tell when you've stopped talking
        (it ignores fans, music hum and keyboard noise, unlike the old loudness check), and falls
        back to the loudness check if the detector can't run."""
        if getattr(config, "SMART_ENDPOINTING", True) and hasattr(self.microphone, "buffer"):
            try:
                if self._live_vad is None:
                    from speech_detector import StreamingVAD
                    self._live_vad = StreamingVAD()
                return self._vad_capture(source, timeout, limit, pause or self.profile.pause)
            except sr.WaitTimeoutError:
                raise
            except Exception as error:
                print(f"[ears] Live speech detector unavailable ({error}) - using the loudness check.")
                config.SMART_ENDPOINTING = False
        return self.recognizer.listen(source, timeout=timeout, phrase_time_limit=limit)

    def _vad_capture(self, source, timeout, limit, pause):
        import numpy as np
        vad = self._live_vad
        vad.reset()
        rate, width, block = source.SAMPLE_RATE, source.SAMPLE_WIDTH, source.CHUNK
        slice_s = vad.FRAME / 16000
        start_level = config.SPEECH_DETECTOR_THRESHOLD
        stop_level = max(0.15, start_level - 0.15)
        preroll = collections.deque(maxlen=max(1, int(0.4 * rate / block)))  # keep the first syllable
        recorded, began, voiced, quiet, talked = [], None, 0, 0.0, 0.0
        waited = 0.0
        while True:
            chunk = source.stream.read(block)
            seconds = len(chunk) / (width * rate)
            samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
            if rate != 16000 and samples.size:
                samples = np.interp(np.linspace(0, samples.size, int(samples.size * 16000 / rate), endpoint=False),
                                    np.arange(samples.size), samples).astype(np.float32)
            probs = vad.feed(samples)
            if began is None:
                preroll.append(chunk)
                waited += seconds
                voiced = voiced + 1 if any(p >= start_level for p in probs) else (voiced if not probs else 0)
                if voiced >= 3:  # ~0.1 s of real speech: you've started talking
                    began = True
                    recorded = list(preroll)
                elif timeout is not None and waited >= timeout:
                    raise sr.WaitTimeoutError("listening timed out while waiting for speech")
                continue
            recorded.append(chunk)
            for p in probs:
                if p >= stop_level:
                    talked += slice_s
                    quiet = 0.0
                else:
                    quiet += slice_s
            # People pause longer after a first word ("Switch... your API to OpenAI"), so be more
            # patient while the phrase is still short.
            needed = pause + (0.35 if talked < 1.2 else 0.0)
            total = len(recorded) * block / rate
            if quiet >= needed or total >= limit:
                break
        return sr.AudioData(b"".join(recorded), rate, width)

    def learn(self, cut_off):
        """Adjust to the user's rhythm: wait longer if we cut them off, a little less otherwise."""
        before = self.profile.pause
        self.profile.adjust(cut_off)
        if abs(self.profile.pause - before) >= 0.05 or cut_off:
            print(f"[ears] Adjusted end-of-speech pause: {before:.2f}s -> {self.profile.pause:.2f}s")

    def _transcribe(self, audio):
        """Turn recorded audio into text: Groq Whisper first, then offline Whisper, then Google."""
        if self.speech_model:
            if time.time() >= self.groq_paused_until:
                try:
                    return self._groq_transcribe(audio)
                except Exception as error:
                    print(f"[ears] Groq speech recognition unavailable ({error}) - using backup for a while.")
                    self.groq_paused_until = time.time() + 120
        if self.whisper:
            try:
                import numpy as np
                raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                segments, _ = self.whisper.transcribe(
                    samples, language=getattr(self, "language", "en") or None, beam_size=1, vad_filter=True,
                    condition_on_previous_text=False,
                )
                segments = list(segments)
                kept = [seg.text for seg in segments if is_real_speech(seg.no_speech_prob, seg.avg_logprob)]
                sure = all(very_confident(seg.no_speech_prob, seg.avg_logprob) for seg in segments)
                return clean_transcript(" ".join(kept), confident=sure)
            except Exception as error:
                print(f"[ears] Offline recognition failed ({error}) - switching to Google.")
                self.whisper = None
        try:
            return self.recognizer.recognize_google(audio).lower()
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as error:
            raise ConnectionError(str(error))

    def _groq_transcribe(self, audio):
        boundary = uuid.uuid4().hex
        wav = normalised_wav(audio)
        fields = {"language": self.language} if getattr(self, "language", "en") else {}
        hint = speech_hint() if getattr(self, "language", "en") in ("en", None, "") else ""
        if hint:
            fields["prompt"] = hint  # tells Whisper how names and commands are spelled
        fields.update({
            "model": self.speech_model,
            "response_format": "verbose_json",
            "temperature": "0",
        })
        body = b""
        for name, value in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                     f"{value}\r\n").encode("utf-8")
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n").encode("utf-8") + wav + f"\r\n--{boundary}--\r\n".encode("utf-8")
        request = urllib.request.Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            data=body,
            headers={
                "Authorization": f"Bearer {os.environ['GROQ_API_KEY'].strip()}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "JOEL-assistant/1.0",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "ignore")
            if error.code == 404 or "model_not_found" in body or "decommissioned" in body:
                old = self.speech_model
                groq_models(refresh=True)
                self.speech_model = pick_speech_model(avoid={old})
                print(f"[ears] Speech model {old} unavailable - switching to: {self.speech_model}")
            raise RuntimeError(f"HTTP {error.code}: {body[:200]}")
        segments = result.get("segments")
        if segments:
            kept = [seg.get("text", "") for seg in segments
                    if is_real_speech(seg.get("no_speech_prob", 0), seg.get("avg_logprob", 0))]
            sure = all(very_confident(seg.get("no_speech_prob", 0), seg.get("avg_logprob", 0)) for seg in segments)
            return drop_echoed_hint(clean_transcript(" ".join(kept), confident=sure), hint, sure)
        return drop_echoed_hint(clean_transcript(result.get("text", ""), confident=False), hint, False)


def speech_hint():
    """A short sentence of words JOEL should expect, so Whisper spells them right
    ("Joel" not "java", "Gemini" not "jemini")."""
    words = list(getattr(config, "SPEECH_VOCABULARY", []))
    try:
        contacts = features._load("contacts.json", {})
        words += [c.get("name", "") for c in contacts.values() if isinstance(c, dict)][:15]
    except Exception as _err:
        errlog.note('joel.speech_hint', _err)
    words = [w for w in dict.fromkeys(w.strip() for w in words) if w]
    return (wake_name() + ", " + ", ".join(words) + ".")[:600] if words else ""


def drop_echoed_hint(text, hint, confident):
    """Whisper sometimes repeats its hint when it hears almost nothing - throw that away."""
    if not text or not hint or confident:
        return text
    simple = lambda s: re.sub(r"[^a-z' ]", " ", s.lower()).split()
    said, expected = simple(text), simple(hint)
    if len(said) >= 4 and " ".join(said) in " ".join(expected):
        return ""
    return text


def normalised_wav(audio):
    """16 kHz WAV with quiet speech boosted (up to 6x) - quiet microphones are a big cause of mishearing."""
    import io as _io
    import wave as _wave
    raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
    try:
        import numpy as np
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        peak = float(np.percentile(np.abs(samples), 99.9)) if samples.size else 0.0
        if 200 < peak < 16000:
            samples = np.clip(samples * min(6.0, 16000 / peak), -32768, 32767)
            raw = samples.astype(np.int16).tobytes()
    except ImportError:
        pass
    out = _io.BytesIO()
    with _wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(raw)
    return out.getvalue()


def is_real_speech(no_speech_prob, avg_logprob):
    """Whisper invents words in silence/noise; drop segments it isn't confident about."""
    return no_speech_prob < 0.5 and avg_logprob > -1.0


def clean_transcript(text, confident=True):
    """Drop known Whisper hallucinations. A bare "Joel" only counts if clearly spoken,
    because Whisper sometimes echoes its spelling hint in silence."""
    text = text.strip().lower()
    simple = re.sub(r"[^a-z' ]", "", text).strip()
    if simple in WHISPER_PHANTOMS:
        return ""
    if simple == re.sub(r"[^a-z' ]", "", wake_name().lower()).strip() and not confident:
        return ""
    return text


def very_confident(no_speech_prob, avg_logprob):
    return no_speech_prob < 0.2 and avg_logprob > -0.6


def wake_name():
    """The wake word as set in Settings (config.WAKE_WORD), e.g. "Joel" or "Friday"."""
    return (str(getattr(config, "WAKE_WORD", "") or "Joel")).strip() or "Joel"


def assistant_name():
    """What the assistant is called, as set in Settings. JOEL unless the user renamed him."""
    return str(getattr(config, "ASSISTANT_NAME", "") or "JOEL").strip() or "JOEL"


def renamed(text):
    """JOEL's own fixed messages, with the name the user gave him."""
    name, wake = assistant_name(), wake_name()
    return re.sub(r"\bHey Joel\b|\bJOEL\b|J\.O\.E\.L\.|\bJoel\b",
                  lambda m: f"Hey {wake}" if m.group().startswith("Hey") else m.group() if name.upper() == "JOEL" else name, str(text))


def wake_words():
    """Spellings that count as the wake word in a transcript. "Joel" keeps its list of near-misses from config.py."""
    name = re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", wake_name().lower())).strip()
    if name == "joel":
        return list(config.WAKE_WORDS)
    joined = name.replace(" ", "")
    return list(dict.fromkeys([name, joined]))  # "mister joel" also matches "misterjoel"


WAKE_HINT = "Joel."  # (kept for anything that imports it; the live value comes from wake_name())
WHISPER_PHANTOMS = {"", "you", "thank you", "thanks for watching", "thank you for watching", "bye",
                    "thanks", "okay", "so", "subtitles by the amaraorg community", "please subscribe"}
