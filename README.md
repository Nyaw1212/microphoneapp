# MicrophoneApp

MicrophoneApp routes a live microphone to a selected speaker or headphones on Windows. Audio passes through memory and is never recorded or saved.

## Run on Windows

Use Windows 10 or 11 and 64-bit Python 3.11 or later. From the repository folder in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

1. Use headphones, or position speakers away from the microphone to reduce feedback.
2. Select a microphone and a speaker. The lists show active Windows audio endpoints. Click **Refresh devices** after connecting or enabling a device.
3. Click **Check mic signal** to test the selected microphone without opening the speaker. Speak and watch for **Signal detected**. Click **Stop mic check**, then click **Start monitoring** to hear the microphone through the selected speaker. The input peak shows the microphone signal before input gain, even while monitoring is muted.
4. Start with a low **Output monitoring volume** and uncheck **Mute monitoring**. **Input gain** changes the signal level before monitoring volume and limiting. **Output monitoring volume** controls the level sent to the speaker.
5. Click **Stop monitoring** before changing devices. **Refresh devices** rescans the device list while stopped.

The app starts stopped and muted. **Restart app** closes the audio stream, saves your settings, and opens a fresh session. Device selections and slider values are saved on normal exit in `%LOCALAPPDATA%\MicrophoneApp\settings.json`.

## Troubleshooting

- **Microphone missing or access denied.** In Windows Settings, open **Privacy & security > Microphone** (Windows 11) or **Privacy > Microphone** (Windows 10). Enable microphone access and allow desktop apps to access the microphone. Check that the input is enabled in Windows sound settings, then refresh.
- **Device busy or pair cannot start.** Close apps using the devices in exclusive mode. Try another input/output pair. The app enables Windows sample-rate conversion when WASAPI devices use different default rates. Matching default formats in Windows sound settings can help if the pair still cannot open.
- **Audio stops or crackles.** Check connections and refresh after disconnecting or reconnecting a device. If crackling persists, try a wired device or a different pair. The app tries low-latency host-managed buffering first, then fixed block sizes when the stream cannot open. Actual end-to-end latency depends on Windows drivers, devices, and their audio buffers.
- **Feedback.** Mute or stop monitoring and use headphones or move the speakers away from the microphone.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests run without audio hardware. To verify the live path, use a real Windows microphone and headphones. Start muted and speak to check the meter. Unmute at low volume and confirm that the selected output plays your voice. Change both sliders, mute again, and confirm silence. Repeat Start and Stop, disconnect a device during monitoring, and close the app during monitoring to check recovery and cleanup.
