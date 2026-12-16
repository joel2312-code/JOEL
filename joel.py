"""
J.O.E.L. - a voice assistant.

Start it with run_joel.bat (Windows), run_joel.command (Mac - double-click it) or ./run_joel.sh (Linux).
Say "Joel" followed by what you want, e.g. "Joel, what's the weather like?"
Say "Joel, shut down" or close the HUD window to quit.
"""

import collections
import datetime
import difflib
import json
import math
import os
import platform
import queue
import random
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import errlog  # noqa: E402
import macos  # noqa: E402

macos.fix_certificates()  # python.org Python on a Mac can't make HTTPS calls without this
# Started with pythonw, or by the supervisor/JOEL app: no console to print to.
WINDOWLESS = sys.stdout is None or os.environ.get("JOEL_WINDOWLESS") == "1"
SUPERVISED = os.environ.get("JOEL_SUPERVISED") == "1"  # supervisor.py restarts him after a crash
RESTART_CODE = 3

if WINDOWLESS:
    # No console to print to, so keep the log in joel.log (fresh file once it passes 1 MB).
    LOG_FILE = BASE / "joel.log"
    mode = "w" if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000 else "a"
    sys.stdout = sys.stderr = open(LOG_FILE, mode, encoding="utf-8", buffering=1)
    print(f"\n===== JOEL started {__import__('datetime').datetime.now():%Y-%m-%d %H:%M} =====")


def show_message(title, text):
    """Tell the user something even when there's no console window."""
    print(f"{title}: {text}")
    if platform.system() == "Darwin" and not (sys.stdin and sys.stdin.isatty()):
        macos.dialog(title, text)  # started from the JOEL app, not a Terminal window
        return
    if WINDOWLESS:
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showinfo(title, text)
            root.destroy()
        except Exception as _err:
            errlog.note('joel.show_message', _err)
    else:
        input("Press Enter to close...")


def already_running():
    """Stop a second copy of JOEL from starting."""
    if platform.system() != "Windows":
        try:
            return macos.already_running(BASE / "data" / "joel.lock")
        except Exception:
            return False
    import ctypes
    global _instance_mutex
    _instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "JOEL_single_instance")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def load_env_file():
    """Load the API key the installer saved in .env."""
    env_file = BASE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                value = value.strip().strip('"').strip("'")
                if value:
                    os.environ.setdefault(key.strip(), value)


load_env_file()
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # harmless Windows cache warning
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import speech_recognition as sr      # noqa: E402

import config                         # noqa: E402
import prefs                          # noqa: E402

prefs.apply(config)  # settings changed in the HUD (data/settings.json) win over config.py
import extras                         # noqa: E402
import features                       # noqa: E402
import safety                         # noqa: E402
import skills                         # noqa: E402

SYSTEM = platform.system()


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
                except Exception:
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
        except Exception:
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

    def listen(self, timeout=None, prefix=b"", language="en"):
        """Wait for a phrase and return it as lowercase text ('' if nothing understood).
        `prefix` is audio already captured (the start of a sentence the user spoke over JOEL)."""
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
    return ("Joel, " + ", ".join(words) + ".")[:600] if words else ""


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
    if simple == re.sub(r"[^a-z' ]", "", WAKE_HINT.lower()).strip() and not confident:
        return ""
    return text


def very_confident(no_speech_prob, avg_logprob):
    return no_speech_prob < 0.2 and avg_logprob > -0.6


WAKE_HINT = "Joel."  # a bare "Joel." transcript must be clearly spoken to count
WHISPER_PHANTOMS = {"", "you", "thank you", "thanks for watching", "thank you for watching", "bye",
                    "thanks", "okay", "so", "subtitles by the amaraorg community", "please subscribe"}


# ======================================================================= GROQ MODELS
GROQ_CHAT_PREFERENCE = [
    "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "moonshotai/kimi-k2-instruct-0905",
    "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b", "openai/gpt-oss-20b",
    "meta-llama/llama-4-maverick-17b-128e-instruct", "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.1-8b-instant",
]
GROQ_SPEECH_PREFERENCE = ["whisper-large-v3-turbo", "whisper-large-v3"]
NOT_CHAT_MODELS = ("whisper", "guard", "tts", "playai", "orpheus", "compound", "prompt-guard", "distil")
NOT_CHAT_EXTRA = ("embed", "dall-e", "image", "audio", "realtime", "moderation", "transcribe", "search",
                  "rerank", "ocr", "veo", "imagen", "babbage", "davinci")


# ===================================================================== AI PROVIDERS
# Every provider below speaks the same "OpenAI-style" chat API, so one brain class drives them all.
# Pick one with BRAIN in config.py (or run set_api_key.bat). Anthropic/Claude has its own class further down.
#   name: (label, API address, key name in .env, default model, where to get a key)
PROVIDERS = {
    "groq":       ("Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "auto",
                   "https://console.groq.com/keys"),
    "openai":     ("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4.1-mini",
                   "https://platform.openai.com/api-keys"),
    "anthropic":  ("Anthropic Claude", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-sonnet-5-5",
                   "https://console.anthropic.com"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "openrouter/auto",
                   "https://openrouter.ai/keys"),
    "gemini":     ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
                   "gemini-3.5-flash-lite", "https://aistudio.google.com/apikey"),
    "mistral":    ("Mistral", "https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-small-latest",
                   "https://console.mistral.ai/api-keys"),
    "deepseek":   ("DeepSeek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat",
                   "https://platform.deepseek.com/api_keys"),
    "xai":        ("xAI Grok", "https://api.x.ai/v1", "XAI_API_KEY", "grok-3-mini", "https://console.x.ai"),
    "together":   ("Together AI", "https://api.together.xyz/v1", "TOGETHER_API_KEY",
                   "meta-llama/Llama-3.3-70B-Instruct-Turbo", "https://api.together.ai/settings/api-keys"),
    "cerebras":   ("Cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", "llama-3.3-70b",
                   "https://cloud.cerebras.ai"),
    "nvidia":     ("NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", "qwen/qwen4-35b-a3b",
                   "https://build.nvidia.com"),
    "ollama":     ("Ollama (offline)", "http://localhost:11434/v1", "", "", "https://ollama.com"),
    "lmstudio":   ("LM Studio (offline)", "http://localhost:1234/v1", "", "", "https://lmstudio.ai"),
    "custom":     ("Custom", "", "CUSTOM_API_KEY", "", ""),
}


def brain_provider():
    name = str(getattr(config, "BRAIN", "groq")).strip().lower()
    return "anthropic" if name == "claude" else name


def provider_info(name=None):
    """(label, base URL, key name, default model, key page) for a provider."""
    name = name or brain_provider()
    label, url, key_env, default, page = PROVIDERS[name]
    if name == "custom":
        url = str(getattr(config, "CUSTOM_BASE_URL", "")).strip()
    if name == "ollama":
        default = config.OLLAMA_MODEL
    if name == "anthropic":
        default = getattr(config, "MODEL", default)
    return label, url.rstrip("/"), key_env, default, page


def provider_keys(name):
    """Every key saved for a provider. In .env you can keep as many as you like:
    GEMINI_API_KEY=..., GEMINI_API_KEY_2=..., GEMINI_API_KEY_3=... (or several separated by commas)."""
    key_env = provider_info(name)[2]
    if not key_env:
        return []
    pattern = re.compile(rf"^{re.escape(key_env)}(?:_(\w+))?$")

    def order(var):
        suffix = pattern.match(var).group(1) or ""
        return (suffix != "", int(suffix) if suffix.isdigit() else 10**6, var)

    keys = []
    for var in sorted((v for v in os.environ if pattern.match(v)), key=order):
        for key in os.environ[var].split(","):
            key = key.strip().strip('"').strip("'").replace(" ", "")
            if key and key not in keys:
                keys.append(key)
    return keys


def provider_key(name=None):
    keys = provider_keys(name or brain_provider())
    return keys[0] if keys else ""


def rotation_providers():
    """Which providers JOEL may switch between, main BRAIN first (see BRAIN_ROTATION in config.py)."""
    main = brain_provider()
    if not getattr(config, "ROTATE_KEYS", True):
        return [main]
    wanted = getattr(config, "BRAIN_ROTATION", "auto")
    if isinstance(wanted, str):
        # "auto" = the main brain, then every other provider you've saved a key for.
        wanted = [name for name in PROVIDERS if name not in ("ollama", "custom")] \
            if wanted.strip().lower() == "auto" else [wanted]
    names = [main]
    for name in wanted:
        name = str(name).strip().lower()
        name = "anthropic" if name == "claude" else name
        if name in PROVIDERS and name not in names:
            names.append(name)
    return names


def key_pool():
    """Every (provider, key) pair JOEL can think with, in the order he should try them."""
    pool = []
    for name in rotation_providers():
        keys = provider_keys(name)
        if not keys and name in ("ollama", "lmstudio", "custom") and name == brain_provider():
            keys = ["none"]  # local servers usually don't need a key
        for number, key in enumerate(keys, 1):
            pool.append({"provider": name, "key": key, "number": number, "count": len(keys)})
    if getattr(config, "ROTATE_KEYS", True):
        # Offline brains (Ollama, LM Studio) go last as a backup. They're skipped automatically
        # whenever they aren't installed or running (see local_running).
        for name in LOCAL_PROVIDERS:
            if not any(s["provider"] == name for s in pool):
                pool.append({"provider": name, "key": "none", "number": 1, "count": 1})
    return pool


LOCAL_PROVIDERS = ("ollama", "lmstudio")
_local_checked = {}


def local_running(name):
    """Is this offline brain (Ollama / LM Studio) installed, running and holding a model? Checked at most
    every 30 seconds, so JOEL notices quickly when you install, start, stop or delete one."""
    if name not in LOCAL_PROVIDERS:
        return True
    checked = _local_checked.get(name)
    if checked and time.time() - checked[0] < 30:
        return checked[1]
    ok = False
    try:
        if name == "ollama":
            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1) as response:
                ok = bool(json.loads(response.read()).get("models"))
        else:
            with urllib.request.urlopen("http://localhost:1234/v1/models", timeout=1) as response:
                ok = any("embed" not in str(m.get("id", "")).lower()
                         for m in json.loads(response.read()).get("data", []))
    except Exception:
        ok = False
    was = checked[1] if checked else None
    _local_checked[name] = (time.time(), ok)
    if was is not None and was != ok:
        print(f"[brain] {PROVIDERS[name][0]} is {'running again' if ok else 'no longer running'}.")
    return ok


KEY_STATUS_FILE = BASE / "data" / "key_status.json"


def _key_id(provider, key):
    """A short fingerprint, so the status file never contains the key itself."""
    import hashlib
    return provider + ":" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _load_key_status():
    try:
        status = json.loads(KEY_STATUS_FILE.read_text(encoding="utf-8"))
        return {k: v for k, v in status.items() if isinstance(v, (int, float)) and v > time.time()}
    except Exception:
        return {}


def _save_key_status(status):
    try:
        KEY_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        live = {k: v for k, v in status.items() if v > time.time()}
        KEY_STATUS_FILE.write_text(json.dumps(live, indent=1), encoding="utf-8")
    except Exception as error:
        print(f"[brain] Couldn't save key status ({error}).")


_model_cache = {}


def provider_models(name=None, refresh=False, key=None):
    """Ask a provider which models this key can use right now (cached)."""
    name = name or brain_provider()
    if name in _model_cache and not refresh:
        return _model_cache[name]
    label, url, _key_env, _default, _page = provider_info(name)
    key = key or provider_key(name) or "none"
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "JOEL-assistant/1.0"}
    if name == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    request = urllib.request.Request(url + "/models", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8")).get("data", [])
        models = [m["id"] for m in data if m.get("active", True)]
        if name == "gemini":
            models = [m.split("/", 1)[1] if m.startswith("models/") else m for m in models]
    except Exception as error:
        print(f"[{name}] Could not list models ({error}).")
        models = []
    _model_cache[name] = models
    return models


def groq_models(refresh=False):
    """Groq's models (still used for speech recognition, web search and screen vision)."""
    return provider_models("groq", refresh)


def is_chat_model(model):
    lowered = model.lower()
    return not any(w in lowered for w in NOT_CHAT_MODELS + NOT_CHAT_EXTRA)


def pick_groq_model(configured, preference, is_candidate, avoid=()):
    available = [m for m in groq_models() if m not in avoid]
    if configured not in ("", "auto") and (configured in available or not available):
        if configured not in avoid:
            return configured
    for model in preference:
        if model in available:
            return model
    candidates = [m for m in available if is_candidate(m)]
    return candidates[0] if candidates else (preference[0] if not available else None)


def configured_model(provider=None):
    """BRAIN_MODEL from config.py ("auto" = the provider's default). BRAIN_MODEL only applies to the
    main BRAIN; backup providers JOEL switches to use their own default (or BACKUP_MODELS)."""
    provider = provider or brain_provider()
    if provider != brain_provider():
        return str((getattr(config, "BACKUP_MODELS", {}) or {}).get(provider, "auto") or "auto").strip()
    model = str(getattr(config, "BRAIN_MODEL", "auto") or "auto").strip()
    if model == "auto" and provider == "groq":
        model = str(getattr(config, "GROQ_MODEL", "auto") or "auto").strip()  # older setting
    return model


def pick_chat_model(avoid=(), provider=None):
    provider = provider or brain_provider()
    if provider == "groq":
        return pick_groq_model(configured_model(provider), GROQ_CHAT_PREFERENCE, is_chat_model, avoid)
    model = configured_model(provider)
    if model in ("", "auto"):
        model = provider_info(provider)[3]
    if model and model not in avoid:
        return model
    # The chosen model doesn't work (or none was set): use the first chat model the provider offers.
    candidates = [m for m in provider_models(provider) if m not in avoid and is_chat_model(m)]
    if provider == "gemini":
        # Prefer real Gemini Flash models; Gemma models are often overloaded and leak their "thoughts".
        candidates.sort(key=lambda m: (not m.startswith("gemini"), "flash" not in m, "preview" in m or "exp" in m))
    return candidates[0] if candidates else None


def pick_speech_model(avoid=()):
    return pick_groq_model(config.GROQ_SPEECH_MODEL, GROQ_SPEECH_PREFERENCE,
                           lambda m: "whisper" in m.lower(), avoid)


# =============================================================================== BRAIN
class BrainError(Exception):
    """An error JOEL can explain out loud."""


def system_prompt():
    now = datetime.datetime.now()
    return (
        f"{config.PERSONALITY} You address the user as '{config.USER_TITLE}'. "
        f"The current date and time is {now.strftime('%A %d %B %Y, %I:%M %p').replace(' 0', ' ')}. "
        f"The user lives in {config.CITY}. You are running on their "
        f"{'Mac (macOS - Command is the shortcut key, apps live in Applications, files in Finder)' if SYSTEM == 'Darwin' else SYSTEM} computer "
        "and can use tools to act on it. Only use a tool when the request needs it. "
        "Your replies are spoken aloud by a speech synthesiser, so keep them to one to three "
        "short sentences unless asked for more, and never use lists, markdown, emojis, URLs "
        "or symbols that sound odd when read. Say times in 12-hour style (3:30 PM). "
        "After using a tool, confirm briefly what you did, once. "
        "Give a single answer: never repeat or restate a sentence, and don't repeat earlier answers "
        "unless asked. "
        "The user's words come from speech recognition and may contain mistakes; guess "
        "sensibly what they meant. If asked what you can do, give a short, fun overview: opening apps, files, "
        "folders, windows and tabs; weather; live web answers; reminders and timers; remembering things; "
        "music and volume control; screenshots; typing text; seeing the screen; email; calendar; and chatting. "
        "Use look_at_screen whenever the user asks about something on their screen or says 'this'. "
        "Use search_conversations when they ask about something you talked about before."
        + memory_prompt() + screen_prompt() + speaker_prompt()
    )


CURRENT_SPEAKER = {"name": None, "known_voices": [], "typed": False}


def speaker_prompt():
    if CURRENT_SPEAKER["typed"] or not CURRENT_SPEAKER["known_voices"]:
        return ""
    name = CURRENT_SPEAKER["name"]
    if name:
        return (f" By voice, the person talking right now is {name}. Use their name now and then, "
                "and apply remembered facts that relate to them.")
    return (" You don't recognise the voice speaking right now (known voices: "
            + ", ".join(CURRENT_SPEAKER["known_voices"]) + "). It may be someone else.")


def screen_prompt():
    import desktop
    title = desktop.active_window_title()
    return (f" The window the user is currently looking at is titled: '{title}'. Use this when they say "
            "'this', 'here' or ask what they're looking at.") if title else ""


def memory_prompt():
    import memory
    facts = memory.for_prompt(safety.request_text())  # the relevant ones once there are many
    if not facts:
        return ""
    return (" Things the user has asked you to remember (use them naturally when relevant): "
            + "; ".join(facts[-40:]) + ".")


REPEAT_STOPWORDS = {"that", "this", "with", "about", "still", "there", "your", "sir", "and", "the",
                    "is", "it", "its", "it's", "now", "today", "currently", "around", "roughly", "near",
                    "expect", "expected", "will", "be", "a", "an", "of", "in", "at", "to", "for"}


def _facts(sentence):
    words = re.findall(r"[a-z0-9']+", sentence.lower())
    numbers = {w for w in words if any(ch.isdigit() for ch in w)}
    content = {w for w in words if w not in REPEAT_STOPWORDS and len(w) > 2 and w not in numbers}
    return numbers, content


THEMES_AVAILABLE = ["violet", "arc", "iron", "frost", "matrix", "stealth"]
# Any of these (or a #hex code) can be JOEL's colour too: "change your colour to hot pink".
COLOUR_NAMES = {
    "aliceblue": "#f0f8ff", "amber": "#ffbf00", "antiquewhite": "#faebd7", "aqua": "#00ffff",
    "aquamarine": "#7fffd4", "azure": "#f0ffff", "baby blue": "#89cff0", "baby pink": "#f4c2c2",
    "beige": "#f5f5dc", "bisque": "#ffe4c4", "black": "#000000", "blanchedalmond": "#ffebcd",
    "blood red": "#c00000", "blue": "#0000ff", "blueviolet": "#8a2be2", "bright blue": "#1e90ff",
    "bright green": "#66ff00", "bright red": "#ff2a2a", "bronze": "#cd7f32", "brown": "#a52a2a",
    "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00", "cherry red": "#d2042d",
    "chocolate": "#d2691e", "copper": "#b87333", "coral": "#ff7f50", "cornflowerblue": "#6495ed",
    "cornsilk": "#fff8dc", "crimson": "#dc143c", "cyan": "#00ffff", "cyan blue": "#00b7eb",
    "dark purple": "#7b2cbf", "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9", "darkgreen": "#006400", "darkgrey": "#a9a9a9", "darkkhaki": "#bdb76b",
    "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f", "darkorange": "#ff8c00", "darkorchid": "#9932cc",
    "darkred": "#8b0000", "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1", "darkviolet": "#9400d3",
    "deeppink": "#ff1493", "deepskyblue": "#00bfff", "dimgray": "#696969", "dimgrey": "#696969",
    "dodgerblue": "#1e90ff", "electric blue": "#7df9ff", "emerald": "#50c878", "firebrick": "#b22222",
    "floralwhite": "#fffaf0", "forestgreen": "#228b22", "fuchsia": "#ff00ff", "gainsboro": "#dcdcdc",
    "ghostwhite": "#f8f8ff", "gold": "#ffd700", "goldenrod": "#daa520", "gray": "#808080", "green": "#008000",
    "greenyellow": "#adff2f", "grey": "#808080", "honeydew": "#f0fff0", "hotpink": "#ff69b4",
    "indianred": "#cd5c5c", "indigo": "#4b0082", "iron man red": "#ff5a45", "ivory": "#fffff0",
    "joel blue": "#38c6ff", "khaki": "#f0e68c", "lavender": "#b57edc", "lavenderblush": "#fff0f5",
    "lawngreen": "#7cfc00", "lemonchiffon": "#fffacd", "light purple": "#cbc3e3", "lightblue": "#add8e6",
    "lightcoral": "#f08080", "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3",
    "lightgreen": "#90ee90", "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa", "lightslategray": "#778899",
    "lightslategrey": "#778899", "lightsteelblue": "#b0c4de", "lightyellow": "#ffffe0", "lilac": "#c8a2c8",
    "lime": "#00ff00", "limegreen": "#32cd32", "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000",
    "mediumaquamarine": "#66cdaa", "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db",
    "mediumseagreen": "#3cb371", "mediumslateblue": "#7b68ee", "mediumspringgreen": "#00fa9a",
    "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585", "midnightblue": "#191970", "mint": "#3eb489",
    "mint green": "#98ff98", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead", "navy": "#000080", "neon blue": "#1f51ff", "neon green": "#39ff14",
    "neon orange": "#ff5f1f", "neon pink": "#ff10f0", "neon purple": "#bc13fe", "neon red": "#ff3131",
    "neon yellow": "#ffff33", "oldlace": "#fdf5e6", "olive": "#808000", "olivedrab": "#6b8e23",
    "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6", "palegoldenrod": "#eee8aa",
    "palegreen": "#98fb98", "paleturquoise": "#afeeee", "palevioletred": "#db7093", "papayawhip": "#ffefd5",
    "peachpuff": "#ffdab9", "peru": "#cd853f", "pink": "#ffc0cb", "plum": "#dda0dd", "powderblue": "#b0e0e6",
    "purple": "#800080", "rebeccapurple": "#663399", "red": "#ff0000", "rose": "#ff007f", "rose gold": "#b76e79",
    "rosybrown": "#bc8f8f", "royalblue": "#4169e1", "ruby": "#e0115f", "saddlebrown": "#8b4513",
    "salmon": "#fa8072", "sandybrown": "#f4a460", "sapphire": "#0f52ba", "seagreen": "#2e8b57",
    "seashell": "#fff5ee", "sienna": "#a0522d", "silver": "#c0c0c0", "sky blue": "#87ceeb", "skyblue": "#87ceeb",
    "slateblue": "#6a5acd", "slategray": "#708090", "slategrey": "#708090", "snow": "#fffafa",
    "springgreen": "#00ff7f", "steelblue": "#4682b4", "tan": "#d2b48c", "teal": "#008080", "thistle": "#d8bfd8",
    "tomato": "#ff6347", "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3", "white": "#ffffff",
    "whitesmoke": "#f5f5f5", "yellow": "#ffff00", "yellowgreen": "#9acd32",
}


def parse_colour(text):
    """A preset theme name, or '#rrggbb' for a colour name / hex code / 'rgb(1,2,3)'. None if not a colour."""
    t = re.sub(r"[^\w\s#(),]", " ", str(text or "").lower())
    t = re.sub(r"\b(the|a|an|colou?r|theme|please|shade of|one|mode)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if t in THEMES_AVAILABLE:
        return t
    m = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", t.replace(" ", ""))
    if m:
        h = m.group(1)
        return "#" + (h if len(h) == 6 else "".join(c * 2 for c in h))
    m = re.fullmatch(r"rgb ?\( ?(\d+) ?, ?(\d+) ?, ?(\d+) ?\)", t)
    if m and all(int(x) <= 255 for x in m.groups()):
        return "#" + "".join(f"{int(x):02x}" for x in m.groups())
    for name in (t, t.replace(" ", ""), t.replace("grey", "gray"), t.replace(" ", "").replace("grey", "gray")):
        if name in COLOUR_NAMES:
            return COLOUR_NAMES[name]
    return None


def is_repeat(sentence, earlier):
    """True if a streamed sentence just repeats one already spoken."""
    return remove_repeats(" ".join(list(earlier) + [sentence])) == remove_repeats(" ".join(earlier)) if earlier else False


def remove_repeats(reply):
    """Drop sentences that restate something already said in the same reply."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s*(?=[A-Z])", reply.strip()) if x.strip()]
    kept, seen = [], []
    seen_plain = set()
    for sentence in sentences:
        plain = re.sub(r"[^a-z0-9]", "", sentence.lower())
        if plain in seen_plain:
            continue  # exact repeat
        seen_plain.add(plain)
        numbers, content = _facts(sentence)
        repeat = False
        for old_numbers, old_content in seen:
            same_numbers = len(numbers) >= 2 and numbers <= old_numbers
            shared = len(content & old_content) / max(1, len(content))
            if same_numbers or (len(content) >= 3 and shared >= 0.5):
                repeat = True
                break
        if not repeat:
            kept.append(sentence)
            seen.append((numbers, content))
    return " ".join(kept)


def trim_history(history, limit=30):
    """Keep recent messages, starting from a plain user message."""
    messages = history[-limit:]
    while messages and not (messages[0]["role"] == "user" and isinstance(messages[0]["content"], str)):
        messages = messages[1:]
    return messages


def fit_tool_history(messages, provider, skip_all=False):
    """Make past tool calls acceptable to the provider we're about to send them to.

    Gemini returns a "thought signature" with each tool call (in extra_content) and rejects the
    next request with error 400 if a past tool call comes back without one. Other providers
    don't use that field. So: for other providers, drop it; for Gemini, keep real signatures, and
    give unsigned calls (made by another provider, or whose signature got lost) Google's official
    "skip the check" signature.
    """
    out = []
    for msg in messages:
        calls = msg.get("tool_calls") if msg.get("role") == "assistant" else None
        if calls:
            if provider != "gemini":
                msg = dict(msg, tool_calls=[{k: v for k, v in c.items() if k != "extra_content"} for c in calls])
            elif skip_all or not gemini_signature(calls[0]):  # Gemini signs only the first of parallel calls
                first = dict(calls[0], extra_content={"google": {"thought_signature": SKIP_SIGNATURE}})
                msg = dict(msg, tool_calls=[first] + list(calls[1:]))
        out.append(msg)
    return out


SKIP_SIGNATURE = "skip_thought_signature_validator"  # Google's documented fallback


def gemini_signature(part):
    extra = part.get("extra_content") if isinstance(part, dict) else None
    return ((extra or {}).get("google") or {}).get("thought_signature") if isinstance(extra, dict) else None


TOOL_GROUPS = {
    "always": ["web_answer", "get_weather", "open_app", "open_website", "search_web", "open_file", "open_folder",
               "set_reminder", "set_timer", "remember", "look_at_screen", "search_conversations", "daily_briefing"],
    r"volume|louder|quieter|mute|music|song|track|pause|play|skip|spotify|youtube|listen": [
        "set_volume", "change_volume", "media_control", "play_on_youtube", "play_on_spotify"],
    r"window|tab|switch|minimi|maximi|close|desktop|chrome|edge|browser|this|that|it\b": [
        "list_windows", "switch_to_window", "window_action", "browser_tab"],
    r"file|folder|document|essay|pdf|download|photo|picture|video|latest|newest|word|excel|powerpoint": [
        "open_file", "open_folder", "open_latest_file"],
    r"note": ["save_note", "read_notes", "clear_notes"],
    r"voice|who am i|recogni|who('s| is) (talking|speaking)": ["learn_voice", "forget_voice", "list_voices",
                                                              "who_is_speaking"],
    r"remember|forget|memory|memories|know about me|my (wife|husband|son|daughter|family|mum|mom|dad|sister|"
    r"brother|friend|birthday|favou?rite)|do you know": ["remember", "forget", "list_memories", "recall_memory"],
    r"remind|reminder|timer|alarm|cancel|focus|study|pomodoro|stopwatch|break": [
        "set_reminder", "list_reminders", "cancel_reminder", "set_timer", "start_focus", "stopwatch"],
    r"battery|lock|sleep|bright|dim|diagnos|status|screenshot|cpu|memory|disk|computer|laptop|pc\b": [
        "system_status", "lock_computer", "sleep_computer", "set_brightness", "run_diagnostics", "take_screenshot"],
    r"cop(y|ied)|clipboard|select|highlight|paste|type|summari|translate|this|explain|fix|proofread": [
        "read_clipboard", "copy_to_clipboard", "get_selected_text", "type_text"],
    r"coin|dice|die\b|random|pick|choose|decide": ["random_choice"],
    r"e-?mail|mail|inbox|gmail|send|reply|message|wrote|from\b": [
        "check_email", "read_email", "send_email", "find_email_address"],
    r"calendar|schedule|event|meeting|class|lesson|appointment|today|tomorrow|week|busy|free|plans": [
        "calendar_events"],
    r"screen|see|look|showing|error|chart|picture|image|page|this|what am i": ["look_at_screen"],
    r"morning|briefing|today|what's up|whats up": ["daily_briefing", "calendar_events", "news_headlines"],
    r"my (notes|document|essay|coursework|homework|file|module|assignment|work)|in my |according to|"
    r"what did i write|my notes|evidence": ["search_documents"],
    r"routine|mode\b": ["run_routine", "create_routine", "delete_routine", "list_routines"],
    r"bold|italic|underline|undo|redo|save|slide|presentation|shortcut|press|key|zoom|refresh|full ?screen": [
        "press_keys"],
    r"tidy|clean ?up|organi[sz]e|sort": ["tidy_downloads", "undo_tidy"],
    r"shut ?down|restart|reboot|sign out|log ?off|turn off the (computer|laptop|pc)": ["power_action"],
    r"wi-?fi|bluetooth|internet off|airplane": ["set_radio"],
    r"disturb|notification|silence|dnd": ["do_not_disturb", "focus_mode"],
    r"focus|concentrat|quiet|distract|interrupt|deep work|leave me|shh|hush|study": ["focus_mode", "start_focus"],
    r"habit|streak|check.?in|\blog\b|\bi(?:'ve| have)? (?:\w+ed|did|drank|went|ran|read|swam|ate|slept|wrote|took|"
    r"had|rode|done)\b|did my": ["habit_check_in", "habit_status", "habit_undo", "habit_remove"],
    r"camera|webcam|holding|in my hand|showing you|show you|look at this|what is this|what's this|whats this|"
    r"can you see|identify|what kind of|photo of|take a (photo|picture)|selfie": ["look_through_camera",
                                                                              "set_camera_access"],
    r"add|put|schedule|book|calendar|event": ["add_calendar_event", "calendar_events"],
    r"whatsapp|text |message|number|contact": ["send_whatsapp", "save_contact", "list_contacts"],
    r"news|headline|happening": ["news_headlines"],
    r"back ?up|restore": ["backup_joel", "restore_joel"],
    r"wrong with you|slow|broken|not working|self.?check|diagnos|problem|bug|error": ["diagnose_myself"],
    r"theme|colou?r|red|gold|green|white|purple|look": ["change_theme", "hud_mode"],
    r"mini|small|smaller|bigger|full size|hud": ["hud_mode"],
    r"translat|interpret|arabic|hindi|malayalam|french|spanish|urdu|tamil|german|chinese|language": [
        "start_translation"],
    r"file|folder|document|move|rename|copy|trash|delete|bin\b|create|undo|txt|desktop|downloads|read (the|my|this)": [
        "find_files", "read_file", "create_file", "move_file", "rename_file", "copy_file", "trash_file",
        "undo_file_action"],
    r"excel|spreadsheet|sheet|xlsx|cell|row|column|word doc|docx|report|table|quote|invoice|budget|undo": [
        "excel_read", "excel_create", "excel_edit", "word_read", "word_create", "word_edit", "undo_file_action"],
    r"web ?page|website|article|link|url|https?:|\.com|\.org|\.ae|blog|page": ["read_webpage", "browser_open",
                                                                               "browser_read"],
    r"browser|form|fill|sign ?up|order|buy|book|log ?in|checkout|click|page|site": [
        "browser_open", "browser_read", "browser_click", "browser_type", "browser_back", "browser_close"],
    r"click|button|menu|app\b|field|tab\b|in (this|the) (app|window)|look at|export|toolbar": [
        "app_look", "app_click", "app_menu", "type_text", "press_keys"],
    r"dark mode|light mode|night mode|appearance": ["dark_mode"],
    r"obsidian|vault|my notes|\bnotes?\b|journal|zettel": ["vault_search", "vault_read", "vault_list", "vault_save",
                                                       "apple_note", "notes_read"],
    r"watch|whenever|automatically|as they arrive|keep (my|the) .* (tidy|sorted)|rule": [
        "watch_folder", "list_watch_rules", "remove_watch_rule"],
    r"apple|reminders? app|text\b|imessage|sms|message": ["apple_reminder", "send_text", "apple_note"],
}


def tools_for(text, previous=()):
    """Pick the tools relevant to a request (plus core ones and those used just before)."""
    lowered = text.lower()
    names = set(TOOL_GROUPS["always"]) | set(previous)
    for pattern, group in TOOL_GROUPS.items():
        if pattern != "always" and re.search(pattern, lowered):
            names.update(group)
    return [t for t in skills.TOOLS if t["name"] in names]


class OpenAIStyleBrain:
    """AI brain for any provider with an OpenAI-style chat API: Groq, OpenAI, OpenRouter, Gemini,
    Mistral, DeepSeek, xAI, Together, Cerebras, Ollama or your own server (see PROVIDERS)."""

    def __init__(self):
        self.history = features.recent_conversation()
        self.pool = key_pool()
        if not self.pool:
            raise BrainError("I don't have any API keys. Run set API key and paste one.")
        self.cooldowns = _load_key_status()
        self.models = {}       # provider -> model in use
        self.bad_models = {}   # provider -> models that didn't work
        self.slot = -1
        main = brain_provider()
        if main in LOCAL_PROVIDERS and not local_running(main):
            print(f"[brain] {provider_info(main)[0]} isn't running on this computer - using another brain instead.")
        self._use(self._first_ready() or 0)
        usable = [s for s in self.pool if local_running(s["provider"])]
        if len(usable) > 1:
            summary = ", ".join(f"{provider_info(p)[0]} x{sum(1 for s in usable if s['provider'] == p)}"
                                for p in dict.fromkeys(s["provider"] for s in usable))
            print(f"[brain] {len(usable)} API keys ready to swap between: {summary}")
        self.tools = [
            {"type": "function",
             "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
            for t in skills.TOOLS
        ]

    # ------------------------------------------------------------------ key rotation
    def _slot_name(self, index=None):
        slot = self.pool[self.slot if index is None else index]
        label = provider_info(slot["provider"])[0]
        return f"{label} key {slot['number']}" if slot["count"] > 1 else label

    def _ready(self, index):
        slot = self.pool[index]
        if not local_running(slot["provider"]):
            return False  # Ollama / LM Studio isn't installed or running: skip it
        return self.cooldowns.get(_key_id(slot["provider"], slot["key"]), 0) <= time.time()

    def _first_ready(self):
        return next((i for i in range(len(self.pool)) if self._ready(i)), None)

    def _use(self, index):
        """Switch to a (provider, key) from the pool."""
        if index == self.slot:
            return
        self.slot = index
        slot = self.pool[index]
        self.provider = slot["provider"]
        self.label, base_url, _key_env, _default, self.key_page = provider_info(self.provider)
        self.URL = base_url + "/chat/completions"
        self.key = slot["key"] or "none"
        if self.provider not in self.models:
            self.models[self.provider] = pick_chat_model(self.bad_models.get(self.provider, ()), self.provider)
        self.model = self.models[self.provider]
        print(f"[brain] Using {self._slot_name()} - model: {self.model}")
        self._changed()

    def _changed(self):
        """Tell the HUD (if it's listening) which API and model are in use now."""
        callback = getattr(self, "on_change", None)
        if callback:
            try:
                callback()
            except Exception as error:
                print(f"[brain] Couldn't update the HUD ({error}).")

    def _prefer_main(self):
        """Go back to the earliest key in the list once its limit has reset."""
        pinned = getattr(self, "pinned", None)
        if pinned:  # the user chose a provider: stay on it (or return to it once its limit resets)
            if self.provider != pinned:
                index = next((i for i, s in enumerate(self.pool) if s["provider"] == pinned and self._ready(i)), None)
                if index is not None:
                    print(f"[brain] {self._slot_name(index)} is available again.")
                    self._use(index)
            return
        index = self._first_ready()
        if index is not None and index < self.slot:
            print(f"[brain] {self._slot_name(index)} is available again.")
            self._use(index)

    # ------------------------------------------------------------------ switching by voice
    def switch_provider(self, name):
        """The user asked for a provider ("switch to Groq"). Stay on it until told otherwise."""
        label = provider_info(name)[0]
        slots = [i for i, s in enumerate(self.pool) if s["provider"] == name]
        if not slots and name in ("ollama", "lmstudio", "custom") and name in PROVIDERS:
            # Local servers (Ollama etc.) don't need a key - add one on the fly so "switch to Ollama" works.
            self.pool.append({"provider": name, "key": "none", "number": 1, "count": 1})
            slots = [len(self.pool) - 1]
        if not slots:
            return f"I don't have a {label} key saved. Add one with set API key, then ask me again."
        if name in LOCAL_PROVIDERS and not local_running(name):
            _local_checked.pop(name, None)  # check again right now, in case it was just started
            if not local_running(name):
                return (f"{label} isn't running on this computer, so I'll stay on {self._slot_name()}. "
                        f"Start it (or install it from {PROVIDERS[name][4]}) and ask me again.")
        ready = [i for i in slots if self._ready(i)]
        self.pinned = name
        self._use(ready[0] if ready else slots[0])
        if not ready:
            return f"Switched to {label}, but it's resting after hitting a limit, so I'll use another one until it's free."
        return f"Switched to {label}. I'm using {self.model} now."

    def unpin_provider(self):
        """Back to the normal order from config.py."""
        self.pinned = None
        index = self._first_ready()
        self._use(index if index is not None else 0)
        return f"Back to normal. I'm on {self._slot_name()} again."

    def test_provider(self, provider=None, model=None):
        """Send a tiny request to one provider (without switching to it). {"ok", "seconds", "model", "error"}."""
        provider = provider or self.provider
        slots = [s for s in self.pool if s["provider"] == provider]
        if not slots:
            return {"ok": False, "error": "No key saved for it", "model": ""}
        _label, base_url, _env, _default, _page = provider_info(provider)
        model = model or self.models.get(provider) or pick_chat_model(self.bad_models.get(provider, ()), provider)
        payload = {"model": model, "max_tokens": 5, "temperature": 0,
                   "messages": [{"role": "user", "content": "Reply with just: OK"}]}
        headers = {"Authorization": f"Bearer {slots[0]['key'] or 'none'}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0"}
        if provider == "anthropic":
            headers.update({"x-api-key": slots[0]["key"], "anthropic-version": "2023-06-01"})
        started = time.time()
        try:
            request = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode(),
                                             headers=headers)
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.loads(response.read().decode("utf-8"))
            ok = bool(data.get("choices"))
            return {"ok": ok, "seconds": round(time.time() - started, 2), "model": str(model),
                    "error": "" if ok else "Empty answer"}
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="ignore")[:200]
            return {"ok": False, "model": str(model), "error": f"Error {error.code}: {body}"}
        except Exception as error:
            return {"ok": False, "model": str(model), "error": f"{type(error).__name__}: {error}"[:200]}

    def provider_status(self):
        others = [provider_info(p)[0] for p in dict.fromkeys(s["provider"] for s in self.pool)
                  if p != self.provider and local_running(p)]
        text = f"I'm using {self.label}, model {self.model}."
        if others:
            text += " I can also switch to " + ", ".join(others[:-1]) + (" or " if len(others) > 1 else "") + others[-1] + "."
        return text

    def _switch_key(self, limit):
        """The current key hit a limit: rest it and move on to the next one that's free."""
        slot = self.pool[self.slot]
        self.cooldowns[_key_id(slot["provider"], slot["key"])] = time.time() + limit.wait
        _save_key_status(self.cooldowns)
        print(f"[brain] {self._slot_name()} {limit.reason} - resting it for {_how_long(limit.wait)}.")
        for step in range(1, len(self.pool)):
            index = (self.slot + step) % len(self.pool)
            if self._ready(index):
                print(f"[brain] Switching to {self._slot_name(index)}.")
                self._use(index)
                return
        waits = [self.cooldowns.get(_key_id(s["provider"], s["key"]), 0) for s in self.pool
                 if local_running(s["provider"])]
        soonest = (min(waits) if waits else time.time() + 60) - time.time()
        if len(self.pool) == 1:
            raise BrainError(f"My {self.label} key {limit.reason}. Add another key with set API key, "
                             "and I'll switch to it automatically next time.")
        raise BrainError(f"All of my API keys have hit their limits. "
                         f"One should be free again in about {_how_long(max(soonest, 1))}.")

    def _endpoint(self):
        """The chosen provider normally; a local Ollama model while the internet is down (if installed)."""
        if time.time() < getattr(self, "offline_until", 0):
            url, model = getattr(self, "offline", (OLLAMA_URL, config.OLLAMA_MODEL))
            return url, model, "local"
        return self.URL, self.model, self.key

    def _request(self, payload):
        url, model, key = self._endpoint()
        payload = dict(payload, model=model)
        payload.pop("reasoning_effort", None)
        if key != "local" and self.provider == "groq" and str(model).startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"  # faster replies
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0", "X-Title": "JOEL"}
        if key != "local" and self.provider == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        return urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)

    def _http_error(self, error):
        body = error.read().decode("utf-8", errors="ignore")
        lowered = body.lower()
        print(f"[brain] error {error.code}: {body[:500]}")
        if time.time() < getattr(self, "offline_until", 0):
            raise BrainError(f"My offline brain isn't ready: run 'ollama pull {config.OLLAMA_MODEL}' once.")
        if (error.code in (401, 403) and "model" not in lowered) or "api key not valid" in lowered \
                or "invalid api key" in lowered or "invalid_api_key" in lowered:
            raise KeyLimited("was rejected", 7 * 24 * 3600)  # until you replace the key
        if error.code == 402 or "insufficient_quota" in body or "credit" in lowered or "billing" in lowered:
            raise KeyLimited("is out of credit", 24 * 3600)
        if error.code == 429 or "rate_limit" in lowered or "resource_exhausted" in lowered:
            daily = any(w in lowered for w in ("per day", "perday", "daily", "tokens per day", "rpd", "tpd"))
            raise KeyLimited("hit its daily limit" if daily else "hit its rate limit",
                             _retry_after(error, body) or (3600 if daily else 60))
        if error.code in (500, 502, 503, 504, 529) or "overloaded" in lowered:
            raise KeyLimited("is overloaded", 30)
        if error.code == 400 and ("tool_use_failed" in body or "tool call validation" in lowered):
            raise ToolCallFailed()
        if error.code == 400 and "thought_signature" in lowered:
            raise SignatureRejected()
        if error.code in (403, 404) or "model_not_found" in body or "decommissioned" in body \
                or "does not exist" in body or "not a valid model" in body:
            raise ModelUnavailable()
        raise BrainError(f"My servers returned an error, code {error.code}.")

    def _open(self, payload):
        """Send a request, moving through the key pool whenever a key hits its limit."""
        network_failures = 0
        while True:
            try:
                return urllib.request.urlopen(self._request(payload), timeout=25)
            except urllib.error.HTTPError as error:
                try:
                    self._http_error(error)
                except KeyLimited as limit:
                    self._switch_key(limit)  # raises BrainError once every key is used up
            except TimeoutError:
                # The internet is fine but this model has stalled: try the next key instead of waiting.
                if len(self.pool) > 1 and internet_ok():
                    self._switch_key(KeyLimited("is stuck right now", 120))
                    continue
                network_failures += 1
                if network_failures >= 2 or not self._go_offline():
                    raise BrainError("I can't reach my servers. Please check the internet connection.")
            except (urllib.error.URLError, ConnectionError):
                if self.provider in LOCAL_PROVIDERS and time.time() >= getattr(self, "offline_until", 0):
                    self._go_offline()  # switches to the next brain, or explains what's wrong
                    continue
                network_failures += 1
                if network_failures >= 2 or not self._go_offline():
                    raise BrainError("I can't reach my servers. Please check the internet connection.")

    def _go_offline(self):
        if self.provider in LOCAL_PROVIDERS:
            _local_checked[self.provider] = (time.time(), False)
            if self.pinned_to_local():
                self.pinned = None  # the brain you picked has gone: fall back to the normal order
            if any(self._ready(i) for i in range(len(self.pool)) if i != self.slot):
                self._switch_key(KeyLimited("isn't running", 30))
                return True
            raise BrainError("My offline brain isn't running, and I don't have another brain to switch to. "
                             "Start Ollama or LM Studio, or add an API key with set API key.")
        if time.time() >= getattr(self, "offline_until", 0):
            backup = offline_backup()
            if backup:
                print(f"[brain] No internet - using the offline model {backup[1]} for a while.")
                self.offline = backup
                self.offline_until = time.time() + 120
                return True
        return False

    def pinned_to_local(self):
        return getattr(self, "pinned", None) in LOCAL_PROVIDERS

    def _post(self, payload):
        with self._open(payload) as response:
            return json.loads(response.read().decode("utf-8"))

    def _post_stream(self, payload, on_text):
        """Stream the reply, passing text to on_text as it arrives. Returns the assembled message."""
        payload = dict(payload, stream=True)
        response = self._open(payload)
        content, calls, signature = [], {}, None
        self.first_token_at = None
        with response:
            for raw in response:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
                if usage:
                    self.last_usage = usage
                if self.first_token_at is None and chunk.get("choices"):
                    self.first_token_at = time.time()
                if chunk.get("error"):
                    problem = str(chunk["error"]).lower()
                    if "tool call validation" in problem or "tool_use_failed" in problem:
                        raise ToolCallFailed()  # the model fumbled an action - ask it again
                    raise BrainError(f"My servers had a problem: {str(chunk['error'])[:120]}")
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if gemini_signature(delta) and not signature:
                        signature = delta["extra_content"]  # Gemini sometimes signs the message, not the call
                    if delta.get("content"):
                        content.append(delta["content"])
                        on_text(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        index = tc.get("index")
                        if index is None:  # some providers (e.g. Gemini) leave the index out
                            known = next((i for i, c in calls.items() if tc.get("id") and c["id"] == tc.get("id")), None)
                            index = known if known is not None else (
                                len(calls) if tc.get("id") else max(calls, default=0))
                        slot = calls.setdefault(index, {"id": "", "type": "function",
                                                                     "function": {"name": "", "arguments": ""}})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["function"]["name"] += fn.get("name") or ""
                        slot["function"]["arguments"] += fn.get("arguments") or ""
                        # Gemini attaches a "thought signature" here and requires it back on the next request.
                        if tc.get("extra_content"):
                            slot["extra_content"] = tc["extra_content"]
        message = {"role": "assistant", "content": "".join(content)}
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls) if calls[i]["function"]["name"]]
            first = message["tool_calls"][0] if message["tool_calls"] else None
            if first is not None and signature and not gemini_signature(first):
                first["extra_content"] = signature
            if not message["tool_calls"]:
                del message["tool_calls"]
        return message

    def _complete(self, use_tools, on_text=None):
        for _attempt in range(3):
            if not self.model:
                raise BrainError(f"{self.label} has no chat models available for this key right now. "
                                 "Set BRAIN_MODEL in config.py to a model name.")
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": system_prompt()}]
                            + fit_tool_history(trim_history(self.history), self.provider,
                                               skip_all=getattr(self, "skip_signatures", False)),
                "max_tokens": 1024,
                "temperature": 0.6,
            }
            if use_tools:
                payload["tools"] = self.tools
                payload["tool_choice"] = "auto"
            started = time.time()
            self.last_usage, self.first_token_at = None, None
            try:
                if on_text and config.STREAM_REPLIES:
                    message = self._post_stream(payload, on_text)
                    self._account(payload, message, started)
                    return message
                data = self._post(payload)
                self.last_usage = data.get("usage")
                message = data["choices"][0]["message"]
                message.pop("reasoning", None)
                calls = message.get("tool_calls")
                if calls and gemini_signature(message) and not gemini_signature(calls[0]):
                    calls[0]["extra_content"] = message.pop("extra_content")
                self._account(payload, message, started)
                return message
            except SignatureRejected:
                if getattr(self, "skip_signatures", False):
                    raise BrainError("Google Gemini rejected my last action. Try asking again.")
                print("[brain] Gemini rejected a thought signature - retrying with the official fallback.")
                self.skip_signatures = True
                continue
            except ModelUnavailable:
                bad = self.bad_models.setdefault(self.provider, set())
                bad.add(self.model)
                print(f"[brain] {self.label} model {self.model} unavailable.")
                provider_models(self.provider, refresh=True, key=self.key)
                self.model = self.models[self.provider] = pick_chat_model(bad, self.provider)
                print(f"[brain] Switching to: {self.model}")
                self._changed()
        raise BrainError(f"I couldn't find a working {self.label} model. Check BRAIN_MODEL in config.py.")

    def ask(self, text, on_sentence=None):
        check_token_limit()
        self._prefer_main()
        self.skip_signatures = False
        skills.TURN += 1
        safety.new_turn(text)
        self.history.append({"role": "user", "content": text})
        splitter = SentenceSplitter(on_sentence) if on_sentence else None
        chosen = tools_for(text, getattr(self, "last_tools", ()))
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["input_schema"]}} for t in chosen]
        self.last_tools = [t["name"] for t in chosen]
        for _ in range(8):  # allow several tool calls in a row (multi-step tasks)
            try:
                message = self._complete(use_tools=True, on_text=splitter.feed if splitter else None)
            except ToolCallFailed:
                print("[brain] The model fumbled an action - asking again.")
                try:
                    message = self._complete(use_tools=True, on_text=splitter.feed if splitter else None)
                except ToolCallFailed:
                    message = self._complete(use_tools=False, on_text=splitter.feed if splitter else None)
            if splitter:
                splitter.flush()
            calls = message.get("tool_calls") or []
            entry = {"role": "assistant", "content": strip_thoughts(message.get("content") or "").strip()}
            if calls:
                entry["tool_calls"] = calls
            self.history.append(entry)
            if not calls:
                return strip_thoughts(message.get("content") or "").strip() or "Done."
            for call in calls:
                name = call["function"]["name"]
                try:
                    arguments = json.loads(call["function"].get("arguments") or "{}") or {}
                except json.JSONDecodeError:
                    arguments = {}
                print(f"[tool] {name}({arguments})")
                result = skills.run(name, arguments)
                print(f"[tool] -> {str(result)[:160]}")
                self.history.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        return "I seem to have got myself in a loop there. Could you ask again?"


def _note(self, command, reply):
    """Record an instantly-handled command so follow-up questions still make sense."""
    self.history += [{"role": "user", "content": command}, {"role": "assistant", "content": reply}]


THOUGHT_BLOCK = re.compile(r"<(thought|thinking|think)>.*?</\1>\s*", re.S | re.I)
THOUGHT_OPEN = re.compile(r"<(thought|thinking|think)>(?!.*</\1>)", re.S | re.I)


def clean_spoken(sentence):
    """Last safety net before JOEL says something: no private notes or stray thought tags."""
    sentence = strip_thoughts(sentence or "")
    if re.match(r"\s*<(thought|thinking|think)>", sentence, re.I):
        return ""  # an unclosed note
    return re.sub(r"</?(thought|thinking|think)>", "", sentence, flags=re.I).strip()


def strip_thoughts(text, partial=False):
    """Remove the model's private <thought>...</thought> notes so they're never spoken."""
    text = THOUGHT_BLOCK.sub("", text or "")
    if not partial:
        text = re.sub(r"<(thought|thinking|think)>.*", "", text, flags=re.S | re.I)
    return text


class SentenceSplitter:
    """Turns streamed text into whole sentences, so JOEL can start speaking the first one early."""

    def __init__(self, on_sentence):
        self.on_sentence = on_sentence
        self.buffer = ""

    ABBREVIATIONS = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Prof|vs|etc|e\.g|i\.e|approx|No)|\b[A-Z])\.$")

    def feed(self, text):
        self.buffer = strip_thoughts(self.buffer + text, partial=True)
        if THOUGHT_OPEN.search(self.buffer):
            return  # inside an unfinished <thought> block - wait for it to close
        while True:
            cut = None
            for match in re.finditer(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(])", self.buffer):
                if match.start() >= 12 and not self.ABBREVIATIONS.search(self.buffer[:match.start()]):
                    cut = match
                    break
            if not cut:
                break
            sentence, self.buffer = self.buffer[:cut.start()], self.buffer[cut.end():]
            self.on_sentence(sentence.strip())

    def flush(self):
        text = strip_thoughts(self.buffer)
        if text.strip():
            self.on_sentence(text.strip())
        self.buffer = ""


def internet_ok():
    """Quick check that the internet works at all (so a slow AI isn't mistaken for no connection)."""
    import socket
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=2).close()
        return True
    except OSError:
        return False


OLLAMA_URL = "http://localhost:11434/v1/chat/completions"
_ollama_checked = {"time": 0, "ok": False}


def ollama_available():
    """Is the free offline AI (Ollama, https://ollama.com) installed and running?"""
    if time.time() - _ollama_checked["time"] < 60:
        return _ollama_checked["ok"]
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as response:
            models = [m.get("name", "") for m in json.loads(response.read()).get("models", [])]
        ok = any(m.split(":")[0] == config.OLLAMA_MODEL.split(":")[0] for m in models)
    except Exception:
        ok = False
    _ollama_checked.update(time=time.time(), ok=ok)
    return ok


LMSTUDIO_URL = "http://localhost:1234/v1"


def offline_backup():
    """(chat URL, model) of a local AI that's running: Ollama first, then LM Studio. None if neither."""
    if ollama_available():
        return OLLAMA_URL, config.OLLAMA_MODEL
    try:
        with urllib.request.urlopen(LMSTUDIO_URL + "/models", timeout=1.5) as response:
            models = [m.get("id") for m in json.loads(response.read()).get("data", []) if m.get("id")]
        chat = [m for m in models if "embed" not in m.lower()]
        if chat:
            return LMSTUDIO_URL + "/chat/completions", chat[0]
    except Exception as _err:
        errlog.note('joel.offline_backup', _err)
    return None


class ToolCallFailed(Exception):
    pass


class SignatureRejected(Exception):
    """Gemini didn't accept a past action's thought signature."""


class ModelUnavailable(Exception):
    pass


class KeyLimited(Exception):
    """This API key can't be used for a while (rate limit, daily quota, no credit, rejected)."""

    def __init__(self, reason, wait):
        super().__init__(reason)
        self.reason, self.wait = reason, max(5, float(wait))


def _retry_after(error, body):
    """How long the provider asked us to wait, in seconds (None if it didn't say)."""
    header = error.headers.get("Retry-After") if error.headers else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    match = re.search(r'"retryDelay"\s*:\s*"([\d.]+)s"', body)  # Gemini
    if match:
        return float(match.group(1))
    match = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", body)  # Groq, OpenAI
    if match:
        return int(match.group(1) or 0) * 3600 + int(match.group(2) or 0) * 60 + float(match.group(3))
    return None


def _how_long(seconds):
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


_token_state = {"warned": "", "allowed": ""}


def check_token_limit():
    """Before each AI request: warn at 80% of the daily limit; at 100% ask, warn or stop (Settings)."""
    budget = int(getattr(config, "DAILY_TOKEN_BUDGET", 0) or 0)
    if budget <= 0:
        return
    used, today = features.tokens_today(), datetime.date.today().isoformat()
    action = str(getattr(config, "TOKEN_LIMIT_ACTION", "ask")).lower()
    if used < budget:
        return
    if action == "warn" or _token_state["allowed"] == today or features.load_setting("tokens_allowed") == today:
        return
    if action == "ask" and safety.ask("keep using the AI today",
                                      f"JOEL has used {used:,} of today's {budget:,} tokens. Carry on for the rest "
                                      "of today?"):
        _token_state["allowed"] = today
        features.save_setting("tokens_allowed", today)
        return
    raise BrainError("I've reached today's token limit, so I'm pausing my AI until tomorrow. "
                     "You can raise the limit in Settings.")


def _account(self, payload, message, started):
    """After each reply: remember how fast it was and add its tokens to today's count (for the HUD)."""
    try:
        self.latency = round((self.first_token_at or time.time()) - started, 2)
        usage = getattr(self, "last_usage", None) or {}
        tokens = usage.get("total_tokens") or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
        if not tokens:  # the provider didn't say: estimate (about 4 characters per token)
            sent = sum(len(json.dumps(m.get("content") or "")) for m in payload.get("messages", []))
            sent += len(json.dumps(payload.get("tools") or [])) if payload.get("tools") else 0
            got = len(message.get("content") or "") + len(json.dumps(message.get("tool_calls") or ""))
            tokens = (sent + got) // 4
        used = features.add_tokens(tokens)
        budget = int(getattr(config, "DAILY_TOKEN_BUDGET", 0) or 0)
        today = datetime.date.today().isoformat()
        if budget and used >= budget * 0.8 and _token_state["warned"] != today:
            _token_state["warned"] = today
            callback = getattr(self, "on_warning", None)
            if callback:
                callback(f"Heads up: {used * 100 // budget}% of today's token limit is used.")
        self._changed()
    except Exception as error:
        print(f"[brain] usage: {error}")


OpenAIStyleBrain._account = _account


class AnthropicBrain:
    """Paid brain using Anthropic's Claude API (console.anthropic.com)."""

    def __init__(self):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.history = features.recent_conversation()

    @property
    def model(self):
        chosen = str(getattr(config, "BRAIN_MODEL", "auto") or "auto").strip()
        return config.MODEL if chosen == "auto" else chosen

    def ask(self, text, on_sentence=None):
        skills.TURN += 1
        safety.new_turn(text)
        reply = self._ask(text)
        if on_sentence:
            on_sentence(reply)
        return reply

    def _ask(self, text):
        a = self.anthropic
        self.history.append({"role": "user", "content": text})
        try:
            for _ in range(6):
                response = self.client.messages.create(
                    model=self.model, max_tokens=500, system=system_prompt(),
                    tools=skills.TOOLS, messages=trim_history(self.history),
                )
                self.history.append({"role": "assistant", "content": response.content})
                if response.stop_reason != "tool_use":
                    reply = " ".join(b.text for b in response.content if b.type == "text").strip()
                    return reply or "Done."
                results = []
                for block in response.content:
                    if block.type == "tool_use":
                        print(f"[tool] {block.name}({block.input})")
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": skills.run(block.name, block.input)})
                self.history.append({"role": "user", "content": results})
        except a.AuthenticationError:
            raise BrainError("My Anthropic API key was rejected.")
        except a.APIConnectionError:
            raise BrainError("I can't reach my servers. Please check the internet connection.")
        except a.APIStatusError as error:
            message = str(getattr(error, "message", error)).lower()
            if "credit" in message or "billing" in message:
                raise BrainError("My Anthropic account is out of credit.")
            raise BrainError(f"My servers returned an error, code {error.status_code}.")
        return "I seem to have got myself in a loop there. Could you ask again?"


GroqBrain = OpenAIStyleBrain  # old name, kept so nothing else breaks
OpenAIStyleBrain.note = _note
AnthropicBrain.note = _note


def make_brain():
    # Claude now runs through the same brain as everyone else (Anthropic's OpenAI-compatible API), so it
    # can share the key pool. The old Claude-only brain is used only if key rotation is switched off.
    # (The separate Anthropic SDK is no longer installed, so Claude always uses this route.)
    return OpenAIStyleBrain()


# ============================================================================== JOEL
UNFINISHED_ENDINGS = {
    "and", "or", "but", "so", "because", "then", "the", "a", "an", "to", "for", "of", "with", "in", "on",
    "at", "my", "your", "his", "her", "their", "our", "this", "that", "is", "are", "was", "um", "uh", "er",
    "erm", "like", "about", "from", "into", "can", "could", "would", "please", "open", "play", "search",
    "remind", "set", "tell", "what's", "whats", "how", "when", "where", "who", "why", "which", "me",
}


def looks_unfinished(command):
    words = re.findall(r"[a-z']+", command.lower())
    if not words:
        return False
    if command.rstrip().endswith((",", "...", "-")):
        return True
    return words[-1] in UNFINISHED_ENDINGS and not (len(words) == 1 and words[0] in ("stop", "please"))


QUICK_REPLIES = ["Done!", "Done.", "Opening it now.", "On screen now.", "Turned it up.", "Turned it down.", "Muted.", "Paused.",
                 "Skipping.", "Going back a track.", "New tab.", "Tab closed.", "Next tab.", "Previous tab.",
                 "Reopened it.", "Locked.", "Got the screenshot.", "Stopwatch started.", "Here's the desktop."]

QUICK_SITES = {
    "youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com", "netflix": "netflix.com",
    "github": "github.com", "chatgpt": "chatgpt.com", "chat gpt": "chatgpt.com", "claude": "claude.ai",
    "instagram": "instagram.com", "twitter": "x.com", "x": "x.com", "facebook": "facebook.com",
    "reddit": "reddit.com", "amazon": "amazon.ae", "wikipedia": "wikipedia.org", "maps": "maps.google.com",
    "google maps": "maps.google.com", "spotify web": "open.spotify.com", "whatsapp web": "web.whatsapp.com",
    "outlook": "outlook.live.com", "google drive": "drive.google.com", "drive": "drive.google.com",
    "google docs": "docs.google.com", "tiktok": "tiktok.com", "twitch": "twitch.tv", "linkedin": "linkedin.com",
}


SHORT_PROVIDER_NAMES = {"gemini": "Gemini", "anthropic": "Claude", "xai": "Grok", "together": "Together",
                        "ollama": "Offline", "openrouter": "OpenRouter", "nvidia": "NVIDIA",
                        "lmstudio": "LM Studio"}


def brain_display(brain):
    """What the HUD shows next to "Brain", e.g. "Groq · gpt-oss-120b"."""
    model = str(getattr(brain, "model", None) or getattr(config, "MODEL", "--"))
    provider = getattr(brain, "provider", None)
    if not provider:
        return model
    name = SHORT_PROVIDER_NAMES.get(provider) or provider_info(provider)[0]
    return f"{name} · {model.split('/')[-1]}"


# What you might say for each provider (speech-to-text often hears "Groq" as "grok" or "grow").
PROVIDER_WORDS = {
    "gemini": "gemini|google|google gemini|jim and i|gemina",
    "groq": "groq|grok|grock|grow|groc|groq cloud",
    "anthropic": "claude|anthropic|clawed|cloud|claud",
    "openai": "openai|open ai|chatgpt|chat gpt|gpt|open a i",
    "mistral": "mistral|mistrial",
    "deepseek": "deepseek|deep seek",
    "openrouter": "openrouter|open router",
    "xai": "xai|x ai|grok ai|elon",
    "together": "together|together ai",
    "cerebras": "cerebras|cerebrus",
    "ollama": "ollama|llama|offline|offline mode|local",
}


def provider_from_words(words, available):
    """Which provider the user named, preferring ones JOEL has a key for."""
    words = re.sub(r"\b(the|your|my|a|an)\b", " ", words)
    words = re.sub(r"\b(api|apis|brain|ai|model|provider|server|servers|instead|one|key)\b", " ", words)
    words = re.sub(r"\s+", " ", words).strip()
    matches = [name for name, pattern in PROVIDER_WORDS.items() if re.fullmatch(rf"(?:{pattern})", words)]
    matches.sort(key=lambda name: name not in available)  # e.g. "grok" -> Groq unless you have an xAI key
    return matches[0] if matches else None


def brain_command(brain, command):
    """'switch to Groq', 'use Claude', 'go back to normal', 'which API are you using'. Returns a reply or None."""
    if not hasattr(brain, "switch_provider"):
        return None
    c = re.sub(r"[^\w\s]", " ", command.lower())
    c = re.sub(r"^(hey |ok |okay |yo )?(joel )?", "", c.strip())
    c = re.sub(r"^((can|could|would) you |please |just |now )+", "", c)
    c = re.sub(r"\s+(please|for me|now|thanks|thank you|instead|from now on)$", "", c).strip()
    c = re.sub(r"\s+", " ", c)
    topic = r"(api|apis|brain|ai|model|provider|server|servers)"
    if re.fullmatch(rf"(what|which) {topic}( are you| r u)? (using|on|running)( right now)?|"
                    rf"what('s| is) your (current )?{topic}|who('s| is) (powering|running) you", c):
        return brain.provider_status()
    if re.fullmatch(rf"(switch|change|go|set it|put it|swap) back( to)?( normal| default| auto| automatic| your main {topic}| the main {topic})?|"
                    rf"(use|go back to) (normal|default|auto|automatic|your main {topic})( mode| {topic})?|"
                    rf"(reset|unlock) (your |the )?{topic}", c):
        return brain.unpin_provider()
    m = re.fullmatch(rf"(?:switch|change|swap|move|set|put)(?: (?:your|the) {topic}s?)?(?: over)? (?:to|into|on) (?P<a>.+)|"
                     rf"(?:use|try)(?: (?:the|your))? (?P<b>.+)", c)
    if not m:
        return None
    name = provider_from_words(m.group("a") or m.group("b"), {s["provider"] for s in brain.pool})
    if name is None:
        return None  # e.g. "use the calculator" - not about the AI, let the rest of JOEL handle it
    return brain.switch_provider(name)


LOOK_AT_SCREEN = re.compile(r"\b(what('s| is) on (my|the) (screen|monitor)|what am i (looking at|seeing)|"
                            r"(look at|read|check|describe) (my|the|this) (screen|window|page)|"
                            r"can you see (my|the) screen)\b", re.I)
CLEAR_HISTORY = re.compile(r"\b(clear|delete|wipe|erase|forget|remove)\b.*\b(history|conversations?|chats?)\b", re.I)
NOT_CHAT_HISTORY = re.compile(r"\b(browser|browsing|chrome|edge|youtube|google|search history|download|clipboard)\b", re.I)


def quick_command(command):
    """Handle everyday commands instantly without asking the AI. Returns a reply, or None."""
    import desktop
    c = re.sub(r"[^\w\s':]", " ", command.lower())
    c = re.sub(r"^(hey |ok |okay |yo )", "", c.strip())
    c = re.sub(r"^((can|could|would) you |please |just |now )+", "", c)
    c = re.sub(r"\s+(please|for me|now|thanks|thank you)$", "", c).strip()
    c = re.sub(r"\s+", " ", c)
    now = datetime.datetime.now()
    try:
        if re.fullmatch(r"(what('s| is) the )?time( is it)?( now| right now)?|what time is it( now)?|tell me the time", c):
            return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
        if re.fullmatch(r"(what('s| is) )?(the )?(date|day)( is it)?( today)?|what('s| is) today('s date)?", c):
            return f"It's {now.strftime('%A, %d %B').replace(' 0', ' ')}."
        if re.fullmatch(r"start (a |the )?stopwatch", c):
            return features.stopwatch("start")
        if re.fullmatch(r"stop (the )?stopwatch", c):
            return features.stopwatch("stop")
        m = re.fullmatch(r"(open|go to|launch|start|pull up) (up )?(the )?(.+?)( app| website| site)?", c)
        if m and re.search(r"\b(timer|stopwatch|focus|session|reminder)\b", m.group(4)):
            m = None  # "start a timer" etc. isn't an app
        if m:
            target = m.group(4).strip()
            if target in QUICK_SITES:
                skills.open_website(QUICK_SITES[target])
                return random.choice(["Opening it now.", "On screen now.", "Done!"])
            launched = desktop.launch_start_app(target) if platform.system() in ("Windows", "Darwin") and \
                not re.search(r"\b(my|file|folder|document|essay|latest|download|the)\b", target) else None
            if launched:
                return random.choice(["Opening it now.", f"{launched[len('Launched '):].rstrip('.')} is opening.", "Done!"])
            return None  # files, folders etc. - let the AI work it out
        if re.fullmatch(r"(turn (it|the volume|the sound) up|volume up|louder|turn up the volume|increase the volume)", c):
            skills.change_volume("up")
            return "Turned it up."
        if re.fullmatch(r"(turn (it|the volume|the sound) down|volume down|quieter|turn down the volume|lower the volume)", c):
            skills.change_volume("down")
            return "Turned it down."
        if re.fullmatch(r"(mute|unmute)( the)?( sound| volume| audio)?", c):
            skills.change_volume("mute")
            return "Muted." if c.startswith("mute") else "Unmuted."
        if re.fullmatch(r"(pause|resume|play|unpause)( the)?( music| song| video| it)?", c):
            skills.media_control("play_pause")
            return "Paused." if c.startswith("pause") else "Done!"
        if re.fullmatch(r"(next|skip)( this)?( song| track| video)?|play the next (song|track)", c):
            skills.media_control("next")
            return "Skipping."
        if re.fullmatch(r"(previous|last|go back a)( song| track| video)?|play the previous (song|track)", c):
            skills.media_control("previous")
            return "Going back a track."
        if re.fullmatch(r"(open a )?new tab|open( a)? tab", c):
            desktop.browser_tab("new")
            return "New tab."
        if re.fullmatch(r"close (this|the|that)( browser)? tab", c):
            desktop.browser_tab("close")
            return "Tab closed."
        if re.fullmatch(r"(go to the )?next tab|switch tab", c):
            desktop.browser_tab("next")
            return "Next tab."
        if re.fullmatch(r"(go to the )?previous tab|go back a tab|last tab", c):
            desktop.browser_tab("previous")
            return "Previous tab."
        if re.fullmatch(r"reopen (the |that |my )?(last |closed )*tab( i closed)?", c):
            desktop.browser_tab("reopen")
            return "Reopened it."
        if re.fullmatch(r"lock (my |the )?(computer|laptop|pc|screen)", c):
            skills.lock_computer()
            return "Locked."
        if re.fullmatch(r"(take a |grab a )?screenshot", c):
            features.take_screenshot()
            return "Got the screenshot."
        if re.fullmatch(r"(show( me)? the desktop|minimi[sz]e everything|hide everything)", c):
            desktop.window_action("", "show_desktop")
            return "Here's the desktop."
        # ---- the HUD's shortcut buttons (and the same phrases spoken) - always handled directly,
        #      so they work the same every time and don't depend on the AI choosing the right tool
        if re.fullmatch(r"(good )?morning( joel)?|(give me |read me |what's |whats )?(my |the |today's )?"
                        r"(daily |morning )?briefing", c):
            hour = now.hour
            greeting = "Good morning!" if hour < 12 else "Good afternoon!" if hour < 18 else "Good evening!"
            return f"{greeting} Here's your briefing. " + features.daily_briefing()
        if re.fullmatch(r"what('s| is|s) on (my |the )?screen( right now)?|what am i looking at|"
                        r"(describe|look at|read) (my |the )?screen", c):
            return features.look_at_screen("What's on the screen?", "window")
        m = re.fullmatch(r"(start |begin )?(a |the )?(focus|study|pomodoro)( session| timer| mode)?( for)? "
                         r"(?P<a>\d+|five|ten|fifteen|twenty|twenty five|thirty|forty five|sixty) ?(minutes?|mins?)"
                         r"( focus| session| of focus)?|(start |begin )?(a |an )?(?P<b>\d+) ?(minutes?|mins?) "
                         r"(focus|study|pomodoro)( session| timer)?", c)
        if m:
            words = {"five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30,
                     "forty five": 45, "sixty": 60}
            amount = m.group("a") or m.group("b")
            minutes = float(words.get(amount, amount))
            task = "study" if re.search(r"\bstudy\b", c) else ""
            return features.start_focus(minutes, task)
        if re.fullmatch(r"(start |begin )?(a |the )?(focus|pomodoro)( session| timer)?", c):
            return features.start_focus(25)
        if re.fullmatch(r"((what|how)('s| is|s) )?(the )?weather( like)?( today| now| right now| outside| in "
                        + re.escape(config.CITY.lower()) + r")?", c):
            return skills.get_weather()
        if re.fullmatch(r"(what('s| is|s) )?(the )?(latest |top |today's )?(news|headlines|news headlines)"
                        r"( today| right now)?|what('s| is|s) happening in the world", c):
            return extras.news_headlines(5)
        if re.fullmatch(r"((list|show|read|tell)( me)?|what are|check) (all )?(my |the )?(reminders|timers|reminders and timers)"
                        r"|(my |any )?reminders|do i have any reminders", c):
            return features.list_reminders()
        if re.fullmatch(r"(flip|toss) a coin|heads or tails", c):
            return features.random_choice("coin")
        if re.fullmatch(r"roll (a )?(die|dice)", c):
            return features.random_choice("dice")
        m = re.fullmatch(r"(set (a |an )?)?(timer|alarm) (for )?(\d+(?:\.\d+)?|a|an|one|two|three|five|ten|fifteen|twenty|thirty) "
                         r"(seconds?|secs?|minutes?|mins?|hours?)( timer)?( for (the )?(.+))?", c) or \
            re.fullmatch(r"set (a |an )?(\d+(?:\.\d+)?|one|two|three|five|ten|fifteen|twenty|thirty) "
                         r"(seconds?|secs?|minutes?|mins?|hours?) timer( for (the )?(.+))?", c)
        if m:
            groups = [g for g in m.groups()]
            words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15,
                     "twenty": 20, "thirty": 30}
            amount_text = next(g for g in groups if g and (g.replace(".", "").isdigit() or g in words))
            unit = next(g for g in groups if g and re.fullmatch(r"(seconds?|secs?|minutes?|mins?|hours?)", g))
            amount = float(words.get(amount_text, amount_text) if amount_text in words else amount_text)
            minutes = amount / 60 if unit.startswith("s") else amount * 60 if unit.startswith("h") else amount
            label = groups[-1] or "timer"
            features.set_timer(minutes, label)
            base = "second" if unit.startswith("s") else "hour" if unit.startswith("h") else "minute"
            return f"Timer set for {amount:g} {base}{'s' if amount != 1 else ''}" + \
                (f" for {label}." if label != "timer" else ".")
    except Exception as error:
        print(f"[quick] {error}")
        return None
    return None


ACKNOWLEDGEMENTS = ["On it!", "Sure thing.", "Gimme a sec.", "Yep, one moment.", "Coming right up.",
                    "Leave it with me.", "Okay, let me check.", "Got it, hang on."]


class Joel:
    def __init__(self, ui_events=None):
        self.ui = ui_events
        self.voice = Voice()
        self.running = True
        self.ears = None
        self.brain = None
        self.inbox = queue.Queue()  # commands typed in the HUD
        from collections import deque
        self.recent = deque(maxlen=60)  # (who, text) for the phone companion page
        self.last_info = {}             # latest HUD info (weather, city...) for the phone companion
        self.companion_url = None
        self.translation = None
        self.wake_event = threading.Event()  # set by the offline "Hey Joel" detector
        self.wake_listener = None
        self.addressed_until = 0.0  # woken on purpose (wake word / click): no voice check needed
        import voiceid
        self.voiceid = voiceid.VoiceID()
        self._speaker_future = None
        self.awake_until = 0.0      # until then, no need to say "Joel"
        self.follow_up_next = False
        self.barged_in = False
        self.barge_audio = b""
        self.spoken_log = deque(maxlen=20)  # (time, text) of what JOEL said lately - to spot his own echo
        self.main_thread = threading.current_thread()
        self.state = None

    def emit(self, kind, value):
        if kind == "state":
            if value == self.state:
                return
            self.state = value
        if kind in ("you", "joel"):
            self.recent.append((kind, str(value)))
        if kind == "info" and isinstance(value, dict):
            self.last_info.update(value)
        if self.ui is not None:
            self.ui.put((kind, value))

    def _remember_spoken(self, text):
        if text:
            self.spoken_log.append((time.time(), str(text)))

    def _is_own_echo(self, heard):
        """True if what the mic heard is just JOEL's own recent words coming back from the speakers."""
        words = re.findall(r"[a-z']+", heard.lower())
        if not words:
            return False
        recent = " ".join(t for when, t in self.spoken_log if time.time() - when < 60).lower()
        if not recent:
            return False
        said = set(re.findall(r"[a-z']+", recent))
        def matches(w):
            return w in said or (len(w) >= 3 and any(w in s or s.startswith(w[:4]) for s in said if len(s) >= 3))
        hits = sum(1 for w in words if matches(w))
        return hits / len(words) >= 0.75

    def speak(self, text):
        self._remember_spoken(text)
        print(f"JOEL: {text}")
        self.emit("state", "speaking")
        self.emit("joel", text)
        watcher, stop = self._start_barge_watch()  # keep listening while he talks, so you can cut in
        self.voice.say(text)
        self._stop_barge_watch(watcher, stop)
        if self.barged_in:
            self.awake_until = time.time() + 8  # he stopped for you: go ahead, no need to say "Joel"
            self.addressed_until = time.time() + 8
            self.follow_up_next = False
            self.emit("state", "awake")
            return
        time.sleep(0.15)  # let the room go quiet
        if self.ears is not None:
            self.ears.needs_flush = True
        if self.follow_up_next:  # the follow-up window starts once he's finished talking
            self.follow_up_next = False
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
        self.emit("state", self._idle_state())

    def _watch_for_barge_in(self, stop):
        """Stop talking the moment the user speaks over him.
        His own voice leaking from the speakers sets a baseline; the user must be clearly louder."""
        from collections import deque
        mic = self.ears.microphone
        block = int(mic.SAMPLE_RATE * 0.03)  # 30 ms
        floor = self.ears.recognizer.energy_threshold * 1.3
        echo_levels, loud_blocks, was_playing = [], 0, False
        recent_audio = deque(maxlen=14)  # ~0.4 s, so the user's first words aren't lost
        try:
            mic.flush()
            while not stop.is_set():
                raw = mic.read_block(block)
                recent_audio.append(raw)
                level = rms(raw)
                if not self.voice.playing:
                    was_playing, echo_levels, loud_blocks = False, [], 0
                    continue
                if not was_playing:
                    was_playing = True
                if len(echo_levels) < 12:  # first ~0.35 s of each sentence: learn how loud he sounds
                    echo_levels.append(level)
                    continue
                recent = sorted(echo_levels[-60:])
                echo = recent[int(len(recent) * 0.9) - 1]
                if level > max(floor, echo * config.BARGE_IN_SENSITIVITY):
                    loud_blocks += 1  # possibly the user - keep it out of the echo estimate
                else:
                    loud_blocks = max(0, loud_blocks - 1)
                    echo_levels.append(level)
                if loud_blocks >= 8:  # ~0.25 s of the user's voice
                    print("[barge-in] User spoke - stopping.")
                    self.barge_audio = b"".join(recent_audio)
                    self.barged_in = True
                    self.voice.stop_speaking()
                    return
        except Exception as error:
            print(f"[barge-in] {error}")

    def _idle_state(self):
        return "awake" if time.time() < self.awake_until else "listening"

    # ---------------------------------------------------------------- HUD controls
    def type_command(self, text):
        text = text.strip()
        if text:
            self.inbox.put(text)

    def wake(self):
        """Clicked the reactor: listen without needing the wake word (or stop talking)."""
        if self.voice.speaking:
            self.voice.stop_speaking()
            return
        self.awake_until = time.time() + 10
        self.addressed_until = time.time() + 10
        if self.ears:
            self.ears.needs_flush = True
        features.play_sound("wake")
        self.emit("state", "awake")

    def interrupt(self):
        self.voice.stop_speaking()
        if getattr(self, "translation", None):
            self.translation = None
            self.emit("info", {"translating": ""})

    def stop(self):
        self.running = False
        self.emit("quit", None)

    # ---------------------------------------------------------------- understanding
    @staticmethod
    def find_command(heard):
        """Return the command if a wake word was heard, '' if only the wake word, None if not addressed."""
        cleaned = re.sub(r"[^\w\s']", " ", heard.lower())
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        match = None
        for word in config.WAKE_WORDS:
            match = re.search(rf"\b{re.escape(word)}\b", cleaned)
            if match:
                break
        if not match:  # near-misses like "jarvi", "garvis", "joels"
            for found in re.finditer(r"[a-z']+", cleaned):
                if len(found.group()) >= 4 and difflib.SequenceMatcher(None, found.group(), "joel").ratio() >= 0.8:
                    match = found
                    break
        if match:
            before = cleaned[:match.start()].strip()
            after = cleaned[match.end():].strip()
            before = re.sub(r"^(hey|hi|ok|okay|yo|oi)\b\s*", "", before).strip()
            return after or before
        return None

    def handle(self, command):
        try:
            import memory
            memory.notice(command)  # facts mentioned in passing -> suggestions in the Memory panel
        except Exception as error:
            print(f"[memory] {error}")
        if re.search(r"\b(shut ?down|power down|goodbye|go to sleep|exit)\b", command) and \
                not re.search(r"\b(computer|laptop|pc|windows|in \d|cancel)\b", command):
            self.speak(random.choice(["Alright, powering down. Catch you later!", "Shutting down. See you soon!",
                                      "Okay, going offline. Later!"]))
            self.stop()
            if self.ui is None:
                os._exit(0)
            return
        if re.fullmatch(r"(never ?mind|cancel|stop|nothing)", command):
            self.speak(random.choice(["No worries.", "Okay, never mind.", "Sure, forget it."]))
            return
        routine = extras.find_routine(command)
        if routine:
            self.run_routine(routine)
            return

        started = time.time()
        self.emit("state", "thinking")
        if LOOK_AT_SCREEN.search(command):  # always really look, rather than letting the AI guess
            self.emit("state", "thinking")
            scope = "screen" if re.search(r"\b(whole|entire|full|all of( my| the)?) screen\b", command, re.I) else "window"
            self._say_reply(command, features.look_at_screen(command, scope))
            return
        if CLEAR_HISTORY.search(command) and not NOT_CHAT_HISTORY.search(command):
            self._say_reply(command, features.clear_history())  # instant and works offline
            return
        quick = self.colour_command(command) or brain_command(self.brain, command) or quick_command(command)
        if quick is not None:  # everyday command: answer instantly, no AI round trip
            if hasattr(self.brain, "note"):
                self.brain.note(command, quick)
            print("[timing] instant command")
            self._say_reply(command, quick)
            return

        # Ask the AI. The reply streams in, and JOEL starts speaking the first sentence straight away.
        self.emit("state", "thinking")
        result, spoken = {}, []
        first_sentence = threading.Event()

        def on_sentence(sentence):
            sentence = clean_spoken(sentence)
            if not sentence or is_repeat(sentence, spoken):
                return
            spoken.append(sentence)
            self._remember_spoken(sentence)
            if not first_sentence.is_set():
                first_sentence.set()
                self.emit("state", "speaking")
            self.voice.say(sentence, wait=False)

        def think():
            try:
                result["reply"] = self.brain.ask(command, on_sentence=on_sentence)
            except BrainError as error:
                result["error"] = error
            except Exception as error:  # keep the main loop alive
                traceback.print_exc()
                result["error"] = BrainError(f"Something went wrong: {error}")

        worker = threading.Thread(target=think, daemon=True)
        worker.start()
        first_sentence.wait(config.ACKNOWLEDGE_AFTER)
        if not first_sentence.is_set() and worker.is_alive():  # taking a moment: acknowledge straight away
            ack = random.choice(ACKNOWLEDGEMENTS).format(title=config.USER_TITLE)
            self._remember_spoken(ack)
            self.voice.say(ack, wait=False)
        while worker.is_alive() and not first_sentence.is_set():
            worker.join(0.05)
        thinking = time.time() - started
        heard = (self.ears.transcribed_at - self.ears.heard_at) if self.ears and self.ears.heard_at else 0
        if spoken:
            print(f"[timing] speech-to-text {heard:.2f}s | first words after {thinking:.2f}s (streaming)")
            watcher, stop = self._start_barge_watch()
            worker.join()
            self.voice.wait_until_done()
            self._stop_barge_watch(watcher, stop)
            reply = " ".join(spoken)
            if "error" in result:
                print(f"[brain] {result['error']}")
            print(f"JOEL: {reply}")
            self.emit("joel", reply)
            self._log_exchange(command, reply)
            self._after_speaking()
            return
        worker.join()
        print(f"[timing] speech-to-text {heard:.2f}s | thinking {time.time() - started:.2f}s")
        if "error" in result:
            self.emit("state", "error")
            features.play_sound("error")
            reply = str(result["error"])
        else:
            reply = result["reply"]
        self._say_reply(command, reply)

    def _log_exchange(self, command, reply):
        if features.history_was_cleared():
            if hasattr(self.brain, "history"):
                self.brain.history = []  # forget this chat too, and don't save the "clear" request
            return
        features.log_conversation(command, reply)

    def _say_reply(self, command, reply):
        reply = remove_repeats(strip_thoughts(reply))
        self._log_exchange(command, reply)
        self.follow_up_next = config.FOLLOW_UP_SECONDS > 0  # answer back without saying "Joel"
        self.voice.first_sound = None
        ready = time.time()
        self.speak(reply)
        if self.voice.first_sound:
            print(f"[timing] voice started {self.voice.first_sound - ready:.2f}s after the reply was ready")

    def _start_barge_watch(self):
        can_barge = (config.BARGE_IN and self.ears is not None and threading.current_thread() is self.main_thread
                     and hasattr(self.ears.microphone, "read_block"))
        self.barged_in = False
        if not can_barge:
            return None, None
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch_for_barge_in, args=(stop,), daemon=True)
        watcher.start()
        return watcher, stop

    def _stop_barge_watch(self, watcher, stop):
        if watcher:
            stop.set()
            watcher.join(1)

    def _after_speaking(self):
        """After a streamed reply: open the follow-up window (or listen right away if interrupted)."""
        if self.barged_in:
            self.awake_until = time.time() + 8
            self.addressed_until = time.time() + 8
            self.emit("state", "awake")
            return
        time.sleep(0.15)
        if self.ears is not None:
            self.ears.needs_flush = True
        if config.FOLLOW_UP_SECONDS > 0:
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
        self.emit("state", self._idle_state())

    # ---------------------------------------------------------------------- routines
    def run_routine(self, name):
        routine = extras.routines().get(name.lower())
        if not routine:
            return f"There's no routine called {name}."
        print(f"[routine] {name}")
        self.emit("state", "thinking")
        said = []
        for step in routine.get("steps", []):
            try:
                if isinstance(step, dict):
                    result = skills.run(step["tool"], step.get("args", {}))
                    if step.get("speak"):
                        said.append(result)
                else:
                    result = quick_command(step)
                    if result is None:
                        result = self.brain.ask(step)
                print(f"[routine]   {step} -> {str(result)[:100]}")
            except Exception as error:
                print(f"[routine]   {step} failed: {error}")
        self._say_reply(name, " ".join([routine.get("say") or f"{name.title()} done."] + said))
        return f"Ran the {name} routine."

    # ---------------------------------------------------------------------- HUD controls
    def change_theme(self, theme):
        """Preset theme (arc, iron, frost, matrix, stealth), any colour name, or a #hex code."""
        value = parse_colour(theme)
        if not value:
            return (f"I don't know the colour '{theme}'. Try a colour like pink, gold or teal, a hex code like "
                    "#ff00aa, or a theme: " + ", ".join(THEMES_AVAILABLE) + ".")
        features.save_setting("theme", value)
        self.emit("theme", value)
        if value in THEMES_AVAILABLE:
            return f"Switched to the {value} theme."
        spoken = re.sub(r"[^\w\s#]", " ", str(theme)).strip().lower()
        spoken = re.sub(r"\b(the|a|an|colou?r|theme|please)\b", "", spoken).strip()
        return f"Done, I'm {spoken} now." if spoken and not spoken.startswith("#") else "Done, new colour on."

    def colour_from_hud(self, value):
        """Colour picked with the HUD's colour button: save it quietly (the page already shows it)."""
        value = parse_colour(value)
        if value:
            features.save_setting("theme", value)
            self.emit("theme", value)

    COLOUR_COMMAND = re.compile(
        r"(?:(?:change|set|switch|turn|make)\s+(?:the\s+|your\s+|my\s+|joel'?s?\s+|the hud'?s?\s+)?"
        r"(?:colou?r|theme|hud colou?r|hud)\s+(?:to|into|as)?\s*|(?:change|turn|make)\s+"
        r"(?:yourself|joel|the hud|you|it)\s+(?:to\s+|into\s+)?|(?:go|be)\s+)(?P<colour>.+)")

    def colour_command(self, command):
        """'change your colour to pink', 'make yourself gold', 'set the theme to #ff00aa' - or None."""
        m = self.COLOUR_COMMAND.fullmatch(command.lower().strip(" .!?"))
        if not m or not parse_colour(m.group("colour")):
            return None
        return self.change_theme(m.group("colour"))

    # ---------------------------------------------------------------------- HUD controls
    def brain_info(self):
        """Everything the HUD's Systems panel shows about the brain."""
        brain = self.brain
        info = {"brain": brain_display(brain) if brain else "--",
                "tokens": {"used": features.tokens_today(),
                           "budget": int(getattr(config, "DAILY_TOKEN_BUDGET", 1_000_000) or 0)}}
        if brain is None:
            return info
        if getattr(brain, "latency", None) is not None:
            info["latency"] = brain.latency
        pool = getattr(brain, "pool", None) or []
        providers = list(dict.fromkeys(slot["provider"] for slot in pool))
        info["brains"] = [{"id": p, "label": SHORT_PROVIDER_NAMES.get(p) or provider_info(p)[0],
                           "model": str((getattr(brain, "models", {}) or {}).get(p) or "").split("/")[-1]}
                          for p in providers]
        info["brain_id"] = getattr(brain, "provider", None)
        info["brain_pinned"] = getattr(brain, "pinned", None)
        return info

    def brain_from_hud(self, provider):
        """A brain picked from the HUD's Brain menu ('auto' = the normal order from config.py)."""
        if not self.brain or not hasattr(self.brain, "switch_provider"):
            return
        message = self.brain.unpin_provider() if provider == "auto" else self.brain.switch_provider(provider)
        self.emit("sys", message)
        self.emit("info", self.brain_info())

    def new_conversation(self):
        """The HUD's 'New conversation' button: start fresh (saved history isn't deleted)."""
        if self.brain is not None:
            self.brain.history = []
        self.emit("reset", None)
        self.emit("sys", "New conversation started.")

    def hud_action(self, action, data):
        """Buttons and panels in the HUD (Settings, Diagnostics, Memory, model tests, toggles...)."""
        text = data.get("text")
        if action == "settings":
            self.emit("settings", dict(prefs.current(config), startup=_startup_enabled()))
        elif action == "settings_save":
            values = dict(text or {})
            if "START_AT_LOGIN" in values:
                import startup
                want = bool(values.pop("START_AT_LOGIN"))
                if want != _startup_enabled():
                    (startup.enable if want else startup.disable)()
            changed = prefs.update(config, values)
            self.emit("sys", "Settings saved." if changed else "Nothing changed.")
            if {"CITY", "TEMPERATURE_UNIT"} & set(changed):
                self.emit("info", {"city": config.CITY})
                def refresh_weather():
                    try:
                        self.emit("info", {"weather": skills.weather_brief()})
                    except Exception as error:
                        print(f"[weather] {error}")
                threading.Thread(target=refresh_weather, daemon=True).start()
            if "DAILY_TOKEN_BUDGET" in changed:
                self.emit("info", self.brain_info())
            if {"DESK_CLOCK_MINUTES", "CAMERA_ENABLED"} & set(changed):
                self.emit("info", self.display_info())
        elif action == "diagnostics":
            import diagnostics
            threading.Thread(target=lambda: self.emit("diagnostics", {
                "checks": diagnostics.checks(self, key_pool=key_pool), "system": diagnostics.os_version()}),
                daemon=True).start()
        elif action == "diag_fix":
            import diagnostics
            if diagnostics.allow(str(text)) == "setup":
                self.emit("setup", setup_info())
            else:
                self.hud_action("diagnostics", {})
        elif action == "test_brain":
            threading.Thread(target=self._test_brains, args=(str(text or "all"),), daemon=True).start()
        elif action == "mic":
            self.mic_off = not bool(text)
            self.emit("info", {"mic": not self.mic_off})
            self.emit("sys", "Microphone on." if not self.mic_off else "Microphone off - type to talk to me.")
        elif action == "voice":
            self.voice.muted = not bool(text)
            if self.voice.muted:
                self.voice.stop_speaking()
            self.emit("info", {"voice": not self.voice.muted})
            self.emit("sys", "Voice on." if not self.voice.muted else "Voice off - I'll answer in text only.")
        elif action == "approvals":
            self.emit("approvals", safety.recent_approvals(60))
        elif action == "backup":
            import maintenance
            try:
                path = maintenance.daily_backup(force=True)
                self.emit("sys", f"Backed up to {path.parent}.")
            except Exception as error:
                self.emit("sys", f"Backup failed: {error}")
        elif action == "open":
            target = {"data": BASE / "data", "folder": BASE, "log": BASE / "joel.log",
                      "backups": None}.get(str(text))
            if text == "backups":
                import maintenance
                target = maintenance.backup_folder()
            if target is not None:
                import desktop
                desktop.open_path(str(target))
        elif action == "setup_save":
            threading.Thread(target=self._setup_save, args=(dict(text or {}),), daemon=True).start()
        elif action == "setup_test":
            threading.Thread(target=self._setup_test, args=(dict(text or {}),), daemon=True).start()
        elif action == "focus":
            import lifestyle
            if text:
                minutes = None
                try:
                    minutes = float(text) if not isinstance(text, bool) else None
                except (TypeError, ValueError):
                    pass
                self.emit("sys", lifestyle.focus_on(minutes))
            else:
                said, held = lifestyle.focus_off()
                if held:
                    threading.Thread(target=self.speak, args=(said + " " + lifestyle.held_summary(held),),
                                     daemon=True).start()
                else:
                    self.emit("sys", said)
            self.emit("info", {"focus": lifestyle.focus_status()})
        elif action in ("habit_check", "habit_undo", "habit_remove", "habit_add"):
            import lifestyle
            name = str(text or "").strip()
            if not name:
                return
            if action in ("habit_check", "habit_add"):
                before = {h["key"]: h["streak"] for h in lifestyle.habits_overview()}
                result = lifestyle.habit_check_in(name)
                after = {h["key"]: h["streak"] for h in lifestyle.habits_overview()}
                milestone = any(v in lifestyle.MILESTONES and v != before.get(k) for k, v in after.items())
                if milestone:
                    threading.Thread(target=self.speak, args=(result,), daemon=True).start()
                else:
                    self.emit("sys", result)
            else:
                self.emit("sys", (lifestyle.habit_undo if action == "habit_undo" else lifestyle.habit_remove)(name))
            self.emit("habits", lifestyle.habits_overview())
        elif action == "memview":
            self.emit("memview", self.memory_view())
        elif action == "hist_del":
            try:
                features.delete_conversation(int(text))
            except (TypeError, ValueError):
                pass
            self.emit("memview", self.memory_view())
        elif action == "hist_clear":
            self.emit("sys", features.clear_history())
            self.emit("memview", self.memory_view())
        elif action == "mem_wipe":
            import memory
            for _ in range(len(memory.facts())):
                memory.delete(0)
            self.emit("sys", "Done - I've forgotten every fact I'd saved about you.")
            self.emit("memory", {"facts": memory.facts(), "suggestions": memory.suggestions()})
            self.emit("memview", self.memory_view())

    def set_camera_access(self, enabled):
        """Voice switch for the camera setting ('turn on the camera'). Saved like the Settings panel switch."""
        enabled = str(enabled).lower() in ("true", "1", "on", "yes")
        prefs.update(config, {"CAMERA_ENABLED": enabled})
        self.emit("info", self.display_info())
        return ("Camera switched on. I'll only take a single photo when you ask, like 'what am I holding?' - "
                "the first time, the HUD window may ask you to allow the camera." if enabled
                else "Camera switched off.")

    def display_info(self):
        """HUD options that live in Settings: desk clock and camera."""
        return {"desk_clock": float(getattr(config, "DESK_CLOCK_MINUTES", 3) or 0),
                "camera": bool(getattr(config, "CAMERA_ENABLED", False))}

    def memory_view(self):
        """Everything JOEL keeps about you, for the Memory viewer."""
        import memory
        import lifestyle
        history = []
        for i, item in enumerate(features.conversation_items()):
            history.append({"i": i, "time": item.get("time", ""), "user": item.get("user", ""),
                            "joel": item.get("joel", "")})
        settings = prefs.current(config)
        shown = []
        for field in settings["fields"]:
            value = settings["values"].get(field["key"])
            if field["type"] == "bool":
                value = "On" if value else "Off"
            elif field["type"] == "hours":
                value = f"{value[0]:02d}:00 - {value[1]:02d}:00" if value else "Off"
            shown.append({"label": field["label"], "value": "" if value is None else str(value)})
        try:
            routines = sorted(json.loads((BASE / "data" / "routines.json").read_text(encoding="utf-8")).keys())
        except (OSError, ValueError, AttributeError):
            routines = []
        return {"facts": memory.facts(), "suggestions": memory.suggestions(), "history": history,
                "settings": shown, "routines": routines, "habits": lifestyle.habits_overview(),
                "theme": features.load_setting("theme", config.THEME),
                "history_days": getattr(config, "HISTORY_DAYS", 30)}

    def _setup_test(self, answers):
        """First-run guide: check the key and run one real command with it, before anything is saved."""
        import set_api_key
        provider = str(answers.get("provider", "groq"))
        key = str(answers.get("key", "")).strip()
        command = str(answers.get("command") or "Introduce yourself in one sentence.").strip()[:300]
        if provider not in PROVIDERS:
            self.emit("setup_test", {"ok": False, "error": "Choose a provider first."})
            return
        label, base_url, key_name, default, _page = PROVIDERS[provider]
        if provider == "custom":
            base_url = str(getattr(config, "CUSTOM_BASE_URL", "")).strip()
        started = time.time()
        models = []
        if key_name:
            models = set_api_key.test_key(provider, base_url, key)
            if models is None:
                self.emit("setup_test", {"ok": False, "error": f"{label} didn't accept that key - check it was "
                                         "copied completely (no spaces at the ends)."})
                return
        elif provider in LOCAL_PROVIDERS and not local_running(provider):
            self.emit("setup_test", {"ok": False, "error": f"{label} isn't running on this computer. Start it "
                                     "(and download a model), then test again."})
            return
        model = provider_info(provider)[3] if provider in ("ollama", "lmstudio") else default
        if provider == "groq" or model in ("", "auto"):
            names = [m if isinstance(m, str) else str(m.get("id", "")) for m in (models or [])]
            preferred = [m for m in GROQ_CHAT_PREFERENCE if m in names] if provider == "groq" else []
            chat = [m for m in names if is_chat_model(m)]
            model = (preferred or chat or names or [model])[0]
        payload = {"model": model, "max_tokens": 120, "temperature": 0.6, "messages": [
            {"role": "system", "content": f"{config.PERSONALITY} You are being tested for the first time by your "
             "new user. Reply in one or two short spoken sentences."},
            {"role": "user", "content": command}]}
        headers = {"Authorization": f"Bearer {key or 'none'}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0"}
        if provider == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            request = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode(),
                                             headers=headers)
            with urllib.request.urlopen(request, timeout=40) as response:
                data = json.loads(response.read().decode("utf-8"))
            reply = (data["choices"][0]["message"].get("content") or "").strip()
            reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S).strip()
            if not reply:
                raise ValueError("the reply was empty")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="ignore")[:160]
            self.emit("setup_test", {"ok": False, "error": f"The key works, but the test question failed "
                                     f"(error {error.code}: {body}). You can still finish - JOEL will pick "
                                     "another model."})
            return
        except Exception as error:
            self.emit("setup_test", {"ok": False, "error": f"The test question failed: {error}"})
            return
        self.emit("setup_test", {"ok": True, "reply": reply, "model": str(model),
                                 "seconds": round(time.time() - started, 1)})

    def _test_brains(self, which):
        brain = self.brain
        if brain is None or not hasattr(brain, "test_provider"):
            self.emit("brain_tests", {"error": "Model tests need the standard brain."})
            return
        providers = list(dict.fromkeys(s["provider"] for s in brain.pool))
        targets = providers if which == "all" else [which]
        for provider in targets:
            self.emit("brain_tests", {provider: {"testing": True}})
            self.emit("brain_tests", {provider: brain.test_provider(provider)})

    def switch_after_test(self, provider):
        """Brain menu: test a provider first, and only switch if it answers."""
        if provider == "auto" or not hasattr(self.brain, "test_provider"):
            self.brain_from_hud(provider)
            return
        self.emit("brain_tests", {provider: {"testing": True}})
        result = self.brain.test_provider(provider)
        self.emit("brain_tests", {provider: result})
        if result.get("ok"):
            self.brain_from_hud(provider)
        else:
            self.emit("sys", f"Didn't switch: {provider_info(provider)[0]} didn't answer ({result.get('error', '')[:80]}).")

    def _setup_save(self, answers):
        """First-run guide: check the key, save it and the basics, then restart into normal mode."""
        import set_api_key
        provider = str(answers.get("provider", "groq"))
        key = str(answers.get("key", "")).strip()
        if provider not in PROVIDERS:
            self.emit("setup_result", {"ok": False, "error": "Choose a provider."})
            return
        label, base_url, key_name, _default, _page = PROVIDERS[provider]
        if key_name and not key:
            self.emit("setup_result", {"ok": False, "error": "Paste your API key."})
            return
        if key_name:
            models = set_api_key.test_key(provider, base_url, key)
            if models is None:
                self.emit("setup_result", {"ok": False, "error": f"{label} didn't accept that key - check it was "
                                           "copied completely."})
                return
            set_api_key.add_key(key_name, key)
            os.environ.setdefault(key_name, key)
        set_api_key.set_config("BRAIN", provider)
        prefs.update(config, {k: answers[k] for k in ("USER_TITLE", "CITY", "TEMPERATURE_UNIT") if answers.get(k)})
        if answers.get("START_AT_LOGIN"):
            import startup
            startup.enable()
        self.emit("setup_result", {"ok": True})
        time.sleep(1.5)
        if getattr(self, "hud_close", None):
            self.hud_close()  # the restarted JOEL opens a fresh HUD window
        restart_joel()

    def phone_link(self):
        """Start the phone companion (once) and return its address for the HUD's QR code."""
        if not self.companion_url:
            import companion
            self.companion_url = companion.start(self)
        return self.companion_url

    def hud_mode(self, mode):
        self.emit("mini", mode == "mini")
        return "Mini mode on - I'll stay small in the corner." if mode == "mini" else "Back to full size."

    # ---------------------------------------------------------------------- translation
    TRANSLATION_VOICES = {
        "arabic": "ar-AE-HamdanNeural", "hindi": "hi-IN-MadhurNeural", "malayalam": "ml-IN-MidhunNeural",
        "tamil": "ta-IN-ValluvarNeural", "urdu": "ur-PK-AsadNeural", "french": "fr-FR-HenriNeural",
        "spanish": "es-ES-AlvaroNeural", "german": "de-DE-ConradNeural", "italian": "it-IT-DiegoNeural",
        "portuguese": "pt-BR-AntonioNeural", "russian": "ru-RU-DmitryNeural", "turkish": "tr-TR-AhmetNeural",
        "chinese": "zh-CN-YunxiNeural", "mandarin": "zh-CN-YunxiNeural", "japanese": "ja-JP-KeitaNeural",
        "korean": "ko-KR-InJoonNeural", "filipino": "fil-PH-AngeloNeural", "tagalog": "fil-PH-AngeloNeural",
        "bengali": "bn-IN-BashkarNeural", "persian": "fa-IR-FaridNeural", "farsi": "fa-IR-FaridNeural",
        "indonesian": "id-ID-ArdiNeural", "dutch": "nl-NL-MaartenNeural", "telugu": "te-IN-MohanNeural",
    }

    def start_translation(self, language):
        language = language.strip().lower()
        if language not in self.TRANSLATION_VOICES:
            return "I can translate English with: " + ", ".join(sorted(set(self.TRANSLATION_VOICES))) + "."
        self.translation = {"language": language, "voice": self.TRANSLATION_VOICES[language],
                            "until": time.time() + 600}
        self.emit("info", {"translating": f"ENGLISH <> {language.upper()}"})
        return (f"Translation mode on: English and {language.title()}. Just talk, no need to say my name. "
                "Say 'stop translating' or press Esc when you're done.")

    def stop_translation(self):
        if getattr(self, "translation", None):
            self.translation = None
            self.emit("info", {"translating": ""})
            self.speak("Translation mode off.")

    def _translation_step(self):
        mode = self.translation
        if time.time() > mode["until"]:
            self.stop_translation()
            return
        self.emit("state", "translating")
        heard = self.ears.listen(timeout=1.5, language=None)
        if not heard:
            return
        print(f"(translate) {heard}")
        if re.search(r"stop (translat|interpret)|translation off|end translation|that's all,? joel", heard, re.I):
            self.stop_translation()
            return
        mode["until"] = time.time() + 600
        self.emit("you", heard)
        language = mode["language"].title()
        try:
            answer = features._groq_chat(getattr(self.brain, "model", "openai/gpt-oss-120b"), [
                {"role": "system", "content": f"You are a live interpreter between English and {language}. If the "
                 f"text is English, translate it into {language}. Otherwise translate it into English. Start your "
                 f"reply with [EN] if you translated into English or [XX] if into {language}, then only the "
                 "translation, nothing else."},
                {"role": "user", "content": heard}], max_tokens=400, timeout=30)
        except Exception as error:
            print(f"[translate] {error}")
            self.speak("Sorry, the translation didn't go through.")
            return
        into_english = answer.strip().startswith("[EN]")
        text = re.sub(r"^\s*\[(EN|XX)\]\s*", "", answer.strip())
        print(f"(translation) {text}")
        self.emit("joel", text)
        self.emit("state", "speaking")
        self.voice.say(text, voice=None if into_english else mode["voice"])
        self.ears.needs_flush = True

    # --------------------------------------------------------------------- main loop
    def run(self):
        self.main_thread = threading.current_thread()
        self.emit("state", "booting")
        if getattr(self, "setup_mode", False):  # first run: the HUD's setup guide saves a key, then restarts
            self.emit("sys", "Welcome! Let's get JOEL set up.")
            self.emit("setup", setup_info())
            while self.running:
                time.sleep(0.5)
            return
        self.emit("sys", "Initialising J.O.E.L. ...")
        try:
            self.brain = make_brain()
            self.emit("sys", f"Neural core online: {getattr(self.brain, 'model', config.MODEL)}")
            self.ears = Ears()
        except OSError as error:
            self.emit("state", "error")
            print(f"[ears] {error}")
            self.speak("I can't access a microphone. Please plug one in or allow microphone access, then restart me.")
            return
        except Exception as error:  # never sit on "Initialising" forever - say what went wrong
            traceback.print_exc()  # (no local "import traceback" here: it broke the crash handler further down)
            self.emit("state", "error")
            self.emit("sys", f"Start-up failed: {type(error).__name__}: {error} (details in joel.log)")
            try:
                self.speak("Something went wrong while I was starting up. The details are in my log file.")
            except Exception as _err:
                errlog.note('joel.Joel.run', _err)
            return
        skills.set_speaker(self.speak)
        self.ears.on_audio = self._start_speaker_check
        if self.ui is not None and hasattr(self.ears.microphone, "listeners"):
            self.ears.microphone.listeners.append(LevelMeter(self.emit))  # live mic level for the HUD
        self._start_wake_engine()
        self.voice.warm_up([a for a in ACKNOWLEDGEMENTS] + QUICK_REPLIES)
        ears_model = self.ears.speech_model or ("whisper (offline)" if self.ears.whisper else "google")
        self.emit("info", {"brain": brain_display(self.brain), "ears": ears_model, "city": config.CITY})
        # Keep the HUD's "Brain" line in step whenever JOEL changes API (by voice or after a limit),
        # and after every reply (speed and today's tokens).
        self.brain.on_change = lambda: self.emit("info", self.brain_info())
        self.brain.on_warning = lambda text: self.emit("sys", text)
        self.emit("info", self.brain_info())
        skills.on_tool = lambda name: self.emit("tool", name)  # lights up the HUD's neural activity panel
        self.emit("sys", f"Audio sensors calibrated: {ears_model}")
        voice_name = config.NEURAL_VOICE if config.VOICE_ENGINE == "neural" else "built-in voice"
        self.emit("sys", f"Voice synthesis ready: {voice_name}")
        self.emit("sys", f"Memory banks: {len(features.memories())} facts, {len(features.upcoming())} reminders")
        threading.Thread(target=self._background, daemon=True).start()
        threading.Thread(target=features.create_shortcuts, daemon=True).start()
        threading.Thread(target=self._load_voice_model, daemon=True).start()
        skills.FUNCTIONS.update({"learn_voice": self.learn_voice, "forget_voice": self.forget_voice,
                                 "list_voices": self.list_voices, "who_is_speaking": self.who_is_speaking,
                                 "run_routine": self.run_routine, "change_theme": self.change_theme,
                                 "hud_mode": self.hud_mode, "start_translation": self.start_translation,
                                 "set_camera_access": self.set_camera_access})
        self.emit("theme", features.load_setting("theme", config.THEME))
        self.emit("info", self.display_info())
        threading.Thread(target=extras.build_index, daemon=True).start()
        import memory
        memory.warm_up()
        import files
        threading.Thread(target=files.run_watcher, daemon=True).start()  # watched-folder rules

        features.play_sound("startup")
        time.sleep(0.8)
        self.speak(self._greeting())

        while self.running:
            try:
                while not self.inbox.empty():  # typed commands first
                    typed = self.inbox.get()
                    print(f"(typed) {typed}")
                    CURRENT_SPEAKER["typed"] = True
                    self.emit("you", typed)
                    self.handle(typed)
                if getattr(self, "translation", None):
                    self._translation_step()
                    continue
                if getattr(self, "mic_off", False):  # microphone switched off in the HUD menu: typing only
                    self.emit("state", "listening")
                    time.sleep(0.2)
                    continue
                self.emit("state", self._idle_state())
                if self._using_wake_engine() and time.time() >= self.awake_until and not self.barge_audio:
                    self.wake_event.wait(0.25)  # nothing is transcribed until "Hey Joel" is heard
                    self.wake_event.clear()
                    continue
                self.wake_event.clear()
                try:
                    prefix, self.barge_audio = self.barge_audio, b""
                    heard = self.ears.listen(timeout=1.5 if not prefix else 2, prefix=prefix)
                except ConnectionError:
                    self.emit("state", "error")
                    self.speak("My speech recognition service is unreachable. Check the internet connection.")
                    time.sleep(5)
                    continue
                if not heard:
                    continue
                print(f"(heard) {heard}")
                command = self.find_command(heard)
                from_barge = bool(prefix)
                if command is None and from_barge and self._is_own_echo(heard):
                    print("[echo] Ignored my own voice coming back through the mic.")
                    self.addressed_until = 0
                    continue
                # A barge-in without "Joel" must be a voice he knows - otherwise it's likely his own echo
                without_name = command is None and (time.time() >= self.addressed_until or from_barge)
                if command is None:
                    if time.time() >= self.awake_until:
                        continue  # not talking to JOEL
                    command = re.sub(r"\s+", " ", re.sub(r"[^\w\s'%.,:-]", " ", heard.lower())).strip(" .,")
                    if not command:
                        continue
                if not (self._using_wake_engine() and time.time() < self.addressed_until):
                    features.play_sound("wake")  # (the detector already chimed)
                self.addressed_until = 0
                self.emit("you", heard)
                if command == "":
                    # Just his name. The user is very likely still talking ("Joel... open YouTube"),
                    # so don't talk over them: chime, turn green and keep listening without clearing
                    # the microphone. (Pausing after his name is normal - it isn't a cut-off,
                    # so it doesn't change how long he waits at the end of sentences.)
                    self.emit("state", "awake")
                    rest = self.ears.listen(timeout=4)
                    if not rest:
                        self.awake_until = time.time() + 6  # stay ready; no need to say "Joel" again
                        continue
                    print(f"(heard, continued) {rest}")
                    again = self.find_command(rest)
                    if again == "":  # just his name again - not a request
                        self.awake_until = time.time() + 6
                        continue
                    self.emit("you", rest)
                    command = again if again else re.sub(r"\s+", " ", re.sub(r"[^\w\s'%.,:-]", " ", rest.lower())).strip(" .,")
                    if not command:
                        self.awake_until = time.time() + 6
                        continue
                self.awake_until = 0
                command = self._finish_sentence(command)
                if not self._identify_speaker(require_known=without_name):
                    continue
                self.handle(command)
            except Exception:
                traceback.print_exc()
                self.emit("state", "error")
                features.play_sound("error")
                self.speak("Whoops, I hit a glitch there. Still running though.")

    def _finish_sentence(self, command):
        """If the user paused mid-sentence ("open my ..."), wait for the rest and learn their rhythm."""
        if not looks_unfinished(command):
            self.ears.learn(cut_off=False)
            return command
        self.ears.learn(cut_off=True)
        self.emit("state", "awake")
        rest = self.ears.listen(timeout=3)
        if rest:
            print(f"(heard, continued) {rest}")
            self.emit("you", "... " + rest)
            return f"{command} {rest}"
        return command

    # ------------------------------------------------------------------- wake word engine
    def _start_wake_engine(self):
        if config.WAKE_ENGINE != "offline" or not hasattr(self.ears.microphone, "listeners"):
            self.emit("sys", "Wake word: speech recognition (say \"Hey Joel\")")
            self.emit("info", {"wake": "HEY JOEL"})
            return
        import wakeword
        listener = wakeword.WakeWordListener(threshold=config.WAKE_WORD_THRESHOLD, on_wake=self._woken,
                                             is_muted=lambda: self.voice.playing)
        listener.start()
        if not listener.ready.wait(30) or listener.error:
            print(f"[wake] Offline wake word unavailable ({listener.error or 'timed out'}); "
                  "listening for 'Joel' with speech recognition instead.")
            self.emit("sys", "Wake word: speech recognition (say \"Joel\")")
            return
        self.ears.microphone.listeners.append(listener)
        self.wake_listener = listener
        print("[wake] Offline 'Hey Joel' detector running.")
        self.emit("sys", "Wake word: offline detector (say \"Hey Joel\")")
        self.emit("info", {"wake": "HEY JOEL"})

    def _woken(self, score, position):
        """Called by the detector the moment it hears "Hey Joel"."""
        print(f"[wake] Heard 'Hey Joel' (score {score:.2f})")
        self.ears.microphone.buffer.trim_before(position)  # keep only what comes after the wake word
        self.ears.needs_flush = False
        self.addressed_until = time.time() + 8
        self.awake_until = time.time() + 8
        self.wake_event.set()
        features.play_sound("wake")
        self.emit("state", "awake")

    def _using_wake_engine(self):
        return self.wake_listener is not None

    # ------------------------------------------------------------------ voice recognition
    def _load_voice_model(self):
        self.voiceid.load_model()
        known = self.voiceid.known()
        self.emit("sys", f"Voice recognition: {self.voiceid.method}, {len(known)} known voice(s)")
        CURRENT_SPEAKER["known_voices"] = known

    def _start_speaker_check(self, audio):
        """Runs as soon as a phrase is recorded, in parallel with speech-to-text."""
        if not self.voiceid.known():
            self._speaker_future = None
            return
        from concurrent.futures import ThreadPoolExecutor
        if not hasattr(self, "_speaker_pool"):
            self._speaker_pool = ThreadPoolExecutor(max_workers=1)
        raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
        self._speaker_future = self._speaker_pool.submit(self.voiceid.identify, raw)

    def _identify_speaker(self, require_known=False):
        """Work out who just spoke. Returns False if the voice lock says to ignore them."""
        CURRENT_SPEAKER["typed"] = False
        known = self.voiceid.known()
        CURRENT_SPEAKER["known_voices"] = known
        if not known:
            CURRENT_SPEAKER["name"] = None
            return True
        future = self._speaker_future
        try:
            name, score = future.result(timeout=3) if future else self.voiceid.identify(self.ears.last_audio_16k())
        except Exception:
            name, score = self.voiceid.identify(self.ears.last_audio_16k())
        CURRENT_SPEAKER["name"] = name
        print(f"[voiceid] speaker: {name or 'unknown'} (match {score:.2f})")
        self.emit("info", {"speaker": name or "UNKNOWN"})
        if require_known and name is None:
            print("[voiceid] Ignoring a follow-up without 'Joel' from a voice I don't know (TV? someone else?).")
            self.awake_until = 0
            return False
        if config.VOICE_LOCK and name is None and score > -1:
            print("[voiceid] Voice lock: ignoring an unrecognised voice.")
            features.play_sound("error")
            return False
        return True

    ENROL_PHRASES = [
        "Hey Joel, this is my voice, and I'd like you to remember it.",
        "The weather looks great today, so let's put some music on and get to work.",
        "Seven bright orange foxes jumped over the quiet river at midnight.",
    ]

    def learn_voice(self, name="owner"):
        name = (name or "owner").strip()
        if not self.ears:
            return "My ears aren't ready yet."
        if self.voiceid.method == "loading":
            return "My voice recognition is still starting up. Try again in a few seconds."
        samples = []
        self.speak(f"Alright, let's learn {'your' if name.lower() in ('owner', 'me', 'my') else name + chr(39) + 's'} "
                   "voice. After each beep, read out the sentence I give you.")
        for phrase in self.ENROL_PHRASES:
            for _attempt in range(2):
                self.speak(f"Say: {phrase}")
                self.emit("joel", f"Read this out: “{phrase}”")
                features.play_sound("wake")
                time.sleep(0.35)
                self.emit("state", "awake")
                audio = self.ears.record(timeout=7, limit=10)
                if audio and len(audio) >= 16000 * 2 * 1.2:
                    samples.append(audio)
                    break
                self.speak("Didn't quite catch that. Once more.")
        if not self.voiceid.enroll(name, samples):
            return "I couldn't get clear enough recordings to learn that voice. Try again somewhere quieter."
        CURRENT_SPEAKER["known_voices"] = self.voiceid.known()
        CURRENT_SPEAKER["name"] = name
        self.emit("info", {"speaker": name})
        return f"Voice learned for {name}. I'll recognise them from now on."

    def forget_voice(self, name):
        removed = self.voiceid.forget(name)
        CURRENT_SPEAKER["known_voices"] = self.voiceid.known()
        return f"Forgotten {removed} voice(s)." if removed else f"I don't have a voice saved for {name}."

    def list_voices(self):
        known = self.voiceid.known()
        lock = " Voice lock is on, so I only respond to these voices." if config.VOICE_LOCK else ""
        return ("Voices I know: " + ", ".join(known) + "." + lock) if known else \
            "I haven't learned anyone's voice yet. Say 'learn my voice' to start."

    def who_is_speaking(self):
        name, score = self.voiceid.last
        if not self.voiceid.known():
            return "I haven't learned any voices yet."
        return f"By voice, that's {name} (match {score:.2f})." if name else \
            f"I don't recognise that voice (closest match {score:.2f})."

    def _greeting(self):
        hour = datetime.datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        name = config.USER_TITLE if config.USER_TITLE.lower() not in ("sir", "ma'am", "madam") else ""
        hey = f"Hey {name}!" if name else "Hey!"
        return random.choice([
            f"{hey} Good {part}. All systems are up, what are we doing today?",
            f"{hey} I'm online and ready when you are.",
            f"Good {part}! Everything's up and running.",
            f"{hey} Back online. What's the plan?",
            f"Morning! Well, technically it's {part}. Anyway, I'm ready." if part != "morning"
            else "Morning! Systems are up and the coffee's on you.",
        ])

    def _proactive_say(self, message):
        """Battery, calendar, internet... alerts. In focus mode only the urgent ones speak now."""
        import lifestyle
        if lifestyle.in_focus() and not lifestyle.is_urgent_alert(message):
            lifestyle.hold(message)
            return
        self.speak(message)

    def _background(self):
        """Reminders, timers and the HUD's weather and reminder panels."""
        last_weather = 0
        import lifestyle
        monitor = features.Monitor(self._proactive_say)
        last_focus, last_habits = None, None
        while self.running:
            try:
                monitor.check()
                for item in features.due_reminders():
                    if lifestyle.in_focus() and not lifestyle.is_urgent_reminder(item):
                        lifestyle.hold(f"Reminder: {item['text']}.")  # read out when focus ends
                        continue
                    features.play_sound("alert")
                    if item["kind"] == "focus":
                        _said, held = lifestyle.focus_off()  # the session is over: end focus mode with it
                        self.speak(random.choice(["Nice work! Focus session's done. Take a five minute break.",
                                                  "Time's up on that focus session. Go stretch your legs!",
                                                  "Focus session complete. You've earned a break."])
                                   + (" " + lifestyle.held_summary(held) if held else ""))
                    elif item["kind"] == "timer":
                        self.speak(f"Hey, your {item['text']} timer's done!")
                    else:
                        self.speak(f"Quick reminder: {item['text']}.")
                if lifestyle.take_expired():  # focus mode ran out by itself
                    _said, held = lifestyle.focus_off()
                    self.speak("Focus time's up. " + (lifestyle.held_summary(held) if held
                                                      else "Nothing came up while you were focusing."))
                focus = lifestyle.focus_status()
                if focus != last_focus:
                    last_focus = focus
                    self.emit("info", {"focus": focus})
                habits = lifestyle.habits_overview()
                if habits != last_habits:
                    last_habits = habits
                    self.emit("habits", habits)
                self.emit("reminders", features.upcoming()[:4])
                if time.time() - getattr(self, "last_news", 0) > 1500 and config.NEWS_TICKER and not focus["on"]:
                    self.last_news = time.time()
                    threading.Thread(target=lambda: self.emit("news", extras.headlines(12)), daemon=True).start()
                if time.time() - last_weather > 1800:
                    last_weather = time.time()
                    try:
                        self.emit("info", {"weather": skills.weather_brief()})
                    except Exception as error:
                        print(f"[weather] {error}")
            except Exception:
                traceback.print_exc()
            time.sleep(1)


# ================================================================================ START
def _startup_enabled():
    try:
        import startup
        return startup.is_enabled()
    except Exception:
        return False


def setup_info():
    """What the first-run guide needs: the providers to choose from."""
    return {"providers": [{"id": p, "label": v[0], "page": v[4], "needs_key": bool(v[2]) and p != "custom"}
                          for p, v in PROVIDERS.items() if p != "custom"],
            "values": {"USER_TITLE": config.USER_TITLE, "CITY": config.CITY,
                       "TEMPERATURE_UNIT": getattr(config, "TEMPERATURE_UNIT", "C")},
            "system": platform.system()}


def watch_supervisor(close_ui):
    """The tray/menu-bar icon asks JOEL to quit or restart by dropping a flag file in data/."""
    quit_flag, restart_flag = BASE / "data" / "control_quit", BASE / "data" / "control_restart"
    while True:
        time.sleep(0.5)
        for flag, code in ((quit_flag, 0), (restart_flag, RESTART_CODE)):
            if flag.exists():
                try:
                    flag.unlink()
                except OSError:
                    pass
                print("[supervisor] " + ("quit" if code == 0 else "restart") + " requested")
                try:
                    close_ui()
                except Exception as _err:
                    errlog.note('joel.watch_supervisor', _err)
                sys.stdout.flush()
                os._exit(code)


def restart_joel():
    """Restart (e.g. after first-run setup). Under the supervisor that's instant; otherwise ask the user."""
    try:
        sys.stdout.flush()
    except Exception as _err:
        errlog.note('joel.restart_joel', _err)
    if SUPERVISED:
        os._exit(RESTART_CODE)
    show_message("JOEL", "Settings saved. Please start JOEL again.")
    os._exit(0)


def main():
    if already_running():
        show_message("JOEL", "JOEL is already running.")
        sys.exit(0)

    provider = brain_provider()
    if provider in PROVIDERS:
        label, base_url, key_name, _default, page = provider_info(provider)
        if provider == "custom":
            key_name = ""  # local servers (LM Studio etc.) usually don't need one
            if not base_url:
                show_message("JOEL needs an address", "BRAIN is \"custom\" but CUSTOM_BASE_URL in config.py "
                             f"is empty. Run {macos.script_name('set_api_key')} or fill it in.")
                sys.exit(1)
    else:
        show_message("Unknown BRAIN", f"BRAIN = \"{config.BRAIN}\" in config.py isn't one I know. Use one of: "
                     + ", ".join(PROVIDERS) + ".")
        sys.exit(1)
    needs_setup = bool(key_name and not key_pool())
    if needs_setup and not (config.SHOW_HUD or WINDOWLESS):
        show_message(f"JOEL needs a {label} key",
                     f"Get a key at {page}, then double-click {macos.script_name('set_api_key')} in the JOEL folder "
                     "and paste it.")
        sys.exit(1)

    hud_class = None
    if config.SHOW_HUD or WINDOWLESS:  # without a console, the HUD is the only way to see/close him
        if getattr(config, "HUD_STYLE", "modern") == "modern":
            try:
                from hud_web import HUD
                hud_class = HUD
            except Exception as error:
                print(f"[hud] Modern HUD unavailable ({error}); using the classic HUD.")
        if hud_class is None:
            try:
                from hud import HUD
                hud_class = HUD
            except Exception as error:  # tkinter missing on some Linux / Homebrew setups
                print(f"HUD unavailable ({error}); running in the terminal instead.")

    if hud_class is None and needs_setup:
        show_message(f"JOEL needs a {label} key",
                     f"Get a key at {page}, then double-click {macos.script_name('set_api_key')} in the JOEL folder "
                     "and paste it.")
        sys.exit(1)
    if hud_class is None:
        threading.Thread(target=watch_supervisor, args=(lambda: None,), daemon=True).start()
        try:
            Joel().run()
        except KeyboardInterrupt:
            print("\nJOEL stopped.")
        return

    events = queue.Queue()
    joel = Joel(events)
    joel.setup_mode = needs_setup  # no API key yet: the HUD opens the first-run guide
    joel.hud_close = lambda: hud.close()
    hud = hud_class(events, on_close=lambda: (setattr(joel, "running", False), hud.close()),
                    on_text=joel.type_command, on_talk=joel.wake, on_stop=joel.interrupt)
    hud.on_theme = joel.colour_from_hud  # the HUD's colour picker
    hud.on_brain = joel.switch_after_test  # the Brain menu in the Systems panel (tests before switching)
    hud.on_action = joel.hud_action        # Settings, Diagnostics, Memory, model tests, toggles...
    hud.on_new_chat = joel.new_conversation
    hud.on_phone = joel.phone_link        # "Show QR" for the phone companion
    features.camera_capture = getattr(hud, "take_photo", None)  # one photo on request (if switched on)
    threading.Thread(target=watch_supervisor, args=(lambda: hud.close(),), daemon=True).start()
    threading.Thread(target=joel.run, daemon=True).start()
    try:
        hud.run()
    except KeyboardInterrupt:
        pass
    print("JOEL stopped.")
    sys.stdout.flush()
    os._exit(0)  # make sure no background thread keeps JOEL alive after the HUD closes


if __name__ == "__main__":
    main()
