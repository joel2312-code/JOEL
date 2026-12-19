"""Lists your microphones. Put the number of the one you want into MIC_INDEX in config.py."""
import sounddevice

print("Microphones (input devices):\n")
default_input = sounddevice.default.device[0]
for index, device in enumerate(sounddevice.query_devices()):
    if device["max_input_channels"] > 0:
        marker = "   <- current default" if index == default_input else ""
        print(f"{index}: {device['name']}{marker}")
input("\nPress Enter to close...")
