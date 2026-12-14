---
title: Trim a video
description: Cut a matched video down to the scenes with the person, saved as a new video.
---

Trim takes a video a scan matched and keeps only the stretches where the person is on screen. The result is a new video; the original is left as it is.

![A trim running in the log, from progress to the finished video](screenshots/trimming.webp)

## Start a trim

1. Scan a folder with the person's reference photos, as in [Using Vaquero](using.md#a-scan-start-to-finish).
2. In the log's **Matches**, a matched MOV, MP4 or M4V video ends its line with **Trim**. Click it.
3. Or right-click the video's name and choose **Trim to Person**.

![Right-click on a matched video in the log: Trim to Person](screenshots/trim-menu.png)

The **Trim** section of the log shows the settings in use, a progress bar, then the new video's name, how many stretches it kept and how long it runs. Click the name to open it.

![The log after a trim: three stretches kept, the new video linked](screenshots/trim-done.png)

## What it keeps

- Every stretch where the person is on screen, including frames that show them with other people.
- The original's audio, cut with the picture to within a frame.
- The original's capture date, location and title.

## The new video

- Saved beside the original, or in the destination folder, as `name.<reference folder>.mp4`. A name already taken gets a number.
- HEVC or H.264, at the highest quality Apple's encoder offers.
- Nothing is written when no frame shows the person, or when the trim is cancelled.
- A trimmed video saved beside the original is a match itself on the next scan of that folder; saving trims to the destination folder keeps them out of it.
- While it is written, the new video is a hidden `.vaquero-trim.partial.mp4` in the same folder; it is removed when the trim ends, or by the next trim into that folder if Vaquero was force quit.

## Settings

**Vaquero > Settings**, or the gear at the top of the window, has a **Trim** section. Its **!** button opens this page.

![The Trim section of Settings](screenshots/settings-trim.png)

| Setting | Default | Choices |
|---|---|---|
| Video format | HEVC | HEVC for smaller files, H.264 for older devices and players |
| Finding the person | Standard | A frame each second; every 2 seconds (Fast); every half second (Thorough, about twice as long) |
| Extra around each scene | None | Half a second or one second kept before and after each stretch |
| Save trimmed videos | Beside the original video | Or in the destination folder set in the main window, created if missing |

## How long it takes

Trim checks the whole video at the **Finding the person** rate, then six frames a second around each sighting. A video up to a minute long is checked at six a second throughout. An 86-minute 1080p video takes about 8 minutes on an M1 Max; writing the new video takes seconds. [How it works](how-it-works.md#trim) has the details.

## Limits

- Trim uses the scan's reference photos and the current match threshold. A video that drops below a raised threshold cannot be trimmed; a new scan adds the **Trim** links again.
- One video at a time, and not during a scan, copy or move.
- AVI and MKV videos are scanned but cannot be trimmed.
- **Cancel** stops a trim; progress also shows in the status line and the menu bar.
