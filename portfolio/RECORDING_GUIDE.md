# Recording the TransmutIQ Demo on Windows

**No demo video has been recorded or included in this repository.** This guide explains how to record one
yourself with tools that are free on Windows 10/11. The app shows synthetic data only (fictional NordWerk GmbH),
so there are no client data concerns. Still check that no API key, `.env` file or personal browser tab appears on
screen.

## 1. Prepare

1. `python scripts\run_demo.py`, then `python -m streamlit run src\transmutiq\app\main.py`.
2. Browser: a new window, 100 % zoom, at least 1600 × 1000. Hide bookmarks (Ctrl+Shift+B). Turn on Windows Focus /
   Do Not Disturb so that no notifications appear.
3. Visit each page once beforehand, so that pm4py renderings are cached and nothing loads slowly during recording.
4. Rehearse with [DEMO_SCRIPT.md](DEMO_SCRIPT.md). Aim for 5–7 minutes.

## 2. Choose a recorder

| Tool | How | Notes |
|---|---|---|
| **Snipping Tool** (Windows 11, recent versions) | Win + Shift + S → video icon (Record) → select the browser window → Start | Simplest. Saves MP4. Microphone audio on newer builds |
| **Xbox Game Bar** | Win + G → Capture → Record (or Win + Alt + R) | Records one app window, saves to `Videos\Captures`. Does not capture the desktop or Explorer |
| **Clipchamp** (preinstalled on Windows 11) | Record → Screen and camera | Built-in trimming, captions and export to 1080p |
| **OBS Studio** (free, obsproject.com) | Source: Window Capture (browser) + Audio Input; Settings → Output → MP4, 1920×1080, 30 fps | Most control: webcam overlay, scenes, noise suppression |

## 3. Record

- Speak slowly. Pause half a second after each click so that viewers can follow.
- Move the mouse deliberately. Zoom the browser (Ctrl + +) for small tables, then reset it (Ctrl + 0).
- Say "synthetic data" and "simulated decisions" in the first 30 seconds.
- If you make a mistake, pause and repeat the sentence; cut it later in Clipchamp.

## 4. Edit and export

- Trim the start and end. Add a title card: "TransmutIQ — AI-assisted AP transformation (synthetic data)".
- Export as MP4 (H.264), 1080p, 30 fps. A 6-minute video is typically 50–150 MB.
- Optional: add captions in Clipchamp (Auto-captions) for accessibility.

## 5. Publish

- Upload to YouTube (Unlisted) or LinkedIn, and link the video in the README under "Screenshots" if you like.
- Large video files should not be committed to Git. Link them instead.
