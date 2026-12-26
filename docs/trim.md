---
title: Trim a video
description: Cut a matched video down to the scenes with the person, saved as a new video.
---

Trim keeps only the stretches of a matched video where the person is on screen. Round up runs it on every matched video it places. The result is a new video; the placed video is left as it is.

![A trim running in the log, from progress to the finished video](screenshots/trimming.webp)

## Trim with Round up

1. Scan a folder with the person's reference photos, as in [Using Vaquero](using.md#a-scan-start-to-finish).
2. Under **Output**, turn on **Videos: Trim to the person**.
3. Click **Round up**. The matches are copied or moved, then each matched video is trimmed, one after another.

The **Trim** section of the log shows the settings in use, one progress bar for all the videos, then each new video's name, how long it runs and how many stretches it kept. Click a name to open it. The status line ends with how many videos were trimmed.

![The log after a trim: three stretches kept, the new video linked](screenshots/trim-done.png)

## What it keeps

- Every stretch where the person is on screen, including frames that show them with other people.
- The person's face turned sideways, in a shot where it also matches.
- The rest of each shot the person is in, also while their face is out of view: up to ten seconds either side of a match by default. A video filmed in one take is one shot.
- Shots where no face shows, between two shots of the person up to ten seconds apart.
- With **Keep the whole shot** off, only the scenes where the face matches, with half a second before and after each by default. Those less than a second apart in the same shot are joined.
- No shots of other people alone: a stretch ends where the camera cuts away from the person or the shot changes into another by a fade, a dissolve or an effect. A slow wipe can go unnoticed.
- The original's audio, cut with the picture to within a frame. The log says whether the new video has audio.
- The original's capture date, location and title.

## The new video

- Saved in the destination, beside the moved or copied video, as `name.<reference folder>.mp4`. A name already taken gets a number.
- HEVC or H.264, at about the original's bitrate or less. H.264 from a video in a newer format gets up to twice that, which it needs for the same picture.
- Nothing is written for a video when no frame shows the person, or when its trim is cancelled.
- Undo of the copy or move leaves trimmed videos in place.
- A video the destination already had, or one the copy or move failed to place, is not trimmed.
- While it is made, its parts are in a hidden `.vaquero-trim.partial` folder in the same place, which takes up to about twice the size of the finished video. The folder is removed when the trim ends. After a crash or a force quit, it is removed the next time Vaquero opens with that drive connected.

## Videos macOS cannot play

MKV, most AVI, HEVC tagged `hev1`, AV1 and VP9 videos are trimmed from a temporary MP4 copy, made before the search in a hidden `.vaquero-copy.partial` folder in the destination and removed in the same way.

- H.264 and HEVC pictures are copied unchanged, which takes seconds. Other formats, H.264 and HEVC in an AVI, and widescreen DVD pictures are encoded as HEVC at twice the original's bitrate or more.
- AAC, AC-3, E-AC-3, ALAC and MP3 sound is copied; DTS, Opus, FLAC and the rest are encoded as AAC. Of several soundtracks, the default one is kept.
- The copy takes about the size of the original, or two to three times that when the picture is encoded. A disk without the room for it is reported and the video is not trimmed.

## Settings

**Vaquero > Settings**, or the gear at the top of the window, has a **Trim** section. Its **!** button opens this page.

![The Trim section of Settings](screenshots/settings-trim.png)

| Setting | Default | Choices |
|---|---|---|
| Video format | HEVC | HEVC for smaller files, H.264 for older devices and players |
| Finding the person | Standard | A frame each second; every 2 seconds (Fast); every half second (Thorough, about twice as long) |
| Extra around each scene | Half a second | With **Keep the whole shot** off: kept before and after each stretch, within its shot: half a second, one second, or none to cut tight |
| Keep the whole shot | Up to 10 seconds | A shot the face matches in is kept from its first frame to its last, up to a cut or any other change of scene, also while the face is out of view: up to 10, 20 or 30 seconds either side of a match, or off |
| Keep faceless shots in between | On | With **Keep the whole shot**: also the shots where no face shows, between two shots of the person up to ten seconds apart |

## How long it takes

Trim checks the whole video at the **Finding the person** rate, then six frames a second for three seconds around where the person appears and leaves. A video up to a minute long is checked at six a second throughout. The more the person appears, the longer it takes: an 88-minute 720p film with the person in half of it takes about ten minutes on an M1 Max. [How it works](how-it-works.md#trim) has the details.

## Limits

- Trim uses the scan's reference photos and the current match threshold.
- One video at a time, after the copy or move. A Round up that is cancelled or stopped trims nothing.
- **Cancel** stops the trims; progress also shows in the status line and the menu bar.
