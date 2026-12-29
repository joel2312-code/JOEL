# Bundled models

`silero_vad_v6.onnx` is the Silero voice-activity detector (MIT licence), used by `speech_detector.py`
to tell real speech apart from background noise.

Source: https://github.com/snakers4/silero-vad

`wake/` is a small keyword model (Apache 2.0 licence), used by `namecheck.py` to listen for "Hey Joel" without sending
any sound off the computer. It is `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` (the int8 files).

Source: https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models
