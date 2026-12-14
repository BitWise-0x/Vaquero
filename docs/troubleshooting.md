---
title: Troubleshooting
description: Fixes for the common problems.
---

| Problem | Fix |
|---|---|
| The face model download fails on first launch | Vaquero tries again by itself, up to four times. If it still fails, check the internet connection and click **Try again** in the status line. The download resumes where it stopped. |
| A reference photo was dropped | It shows someone else. Remove it or replace it. See [Reference photos](reference-photos.md#messages). |
| `reference has no face` | No face was found, usually a profile, a covered face or a very small one. Replace it with a clearer photo. |
| `the reference photos show two people about equally often` | Add a photo of the person alone. |
| Expected matches are missing | Open the scan report, sort by score, and lower the threshold to just below the missed files. See [Scores and the threshold](using.md#scores-and-the-threshold). |
| A folder on a drive or share cannot be read | Vaquero shows a window with **Open Settings**. Allow Vaquero in **System Settings > Privacy & Security > Files and Folders**. |
| A file cannot be read | It is logged and skipped; the scan continues. |
| `... is not responding` | A folder is on a network share or drive that does not answer. Check the connection, then try again. |
| A drive or share disconnects during a scan | The scan stops, says which folder went away, and keeps every file it scanned before that. |
| `the drive ... is not connected` | A saved folder is on a drive or share that is not mounted. Connect it, then click **Scan** or **Round up**. |
| `No permission to use ...` | The folder's own permissions deny access. Fix them in Finder > Get Info > Sharing & Permissions. |
| A video has no **Trim** link | Only matched MOV, MP4 and M4V videos can be trimmed. AVI and MKV are scanned but not trimmed. See [Trim a video](trim.md#limits). |
| `Trim needs a scan first` | Scan with the person's reference photos, then click **Trim** on the video's line. |
| `Trim works on this scan's matched videos at the current threshold` | The link is from an earlier scan, or the video no longer matches at the threshold. Scan again or lower the threshold. |
| `no frame of ... shows ...` | Nothing was written. The person is too small, turned away or not in the video; lower the threshold, or pick **Thorough** under **Finding the person** in **Settings**. |
| `no permission to add files to ...` | The folder trimmed videos are saved to cannot be written. Pick another destination, or save beside the original in **Settings**. |
| The menu bar icon is missing | The menu bar is full: on a Mac with a notch, icons beyond it are hidden. Quit an app with a menu bar icon, or turn on **Show Vaquero in the Dock** in **Settings**. |
| No notification when a job finishes | Allow Vaquero in **System Settings > Notifications**, and check that **Notify me when a scan, copy, move or trim finishes in the background** is on in **Settings**. |
| **Open Vaquero at login** says it is waiting for approval | Click **Login Items** under it and turn on Vaquero. |
| `Vaquero is already open` | Only one copy runs at a time. Find it in the Dock or the menu bar. |
| Undo left some files alone | They changed after the copy or move, or their original is gone; each is noted in the log. Undo leaves them so nothing is lost. |
| `Something went wrong` | The details, with the full error, are in `vaquero.log`. See [Files](files.md). |
| `Stopped: ... free and the files need ...` | The destination cannot hold the matches. Nothing was moved or copied. Free space or pick another destination. |
| `Stopped: ... cannot take more files` | The destination is full or read-only. Free space or pick another destination, then click **Round up** again; files already done are not repeated. |
| `Stopped: ... is no longer available` | The destination drive or share was disconnected. Reconnect it and click **Round up** again. |
| "Still finishing the current file" on close | A long video is mid-read. Close again a moment later. |
