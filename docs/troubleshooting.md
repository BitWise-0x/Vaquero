---
title: Troubleshooting
description: Fixes for the common problems.
---

| Problem | Fix |
|---|---|
| The face model download fails on first launch | Vaquero tries again by itself, up to four times. If it still fails, check the internet connection and click **Try again** in the status line. The download resumes where it stopped. |
| A reference photo was dropped | It shows someone else. Remove it or replace it. See [Reference photos](reference-photos.md#messages). |
| `reference has no face` | No face was found, usually a profile, a covered face or a very small one. Replace it with a clearer photo. |
| `reference kept, but its face is a poor match for the others` | The photo is used, but may show someone else or a hard angle. Replace it with a clearer photo. |
| `the reference photos show two people about equally often` | Add a photo of the person alone. |
| Expected matches are missing | Open the scan report, sort by score, and lower the threshold to just below the missed files. See [Scores and the threshold](using.md#scores-and-the-threshold). |
| A folder on a drive or share cannot be read | Vaquero shows a window with **Open Settings**. Allow Vaquero in **System Settings > Privacy & Security > Files and Folders**. |
| A file cannot be read | It is logged and skipped; the scan continues. |
| `... could be read only in part`, `no frame of ... could be read` | The video is damaged or incomplete. The parts that can be read are still checked. |
| `... is not responding` | A folder is on a network share or drive that does not answer. Check the connection, then try again. |
| A drive or share disconnects during a scan | The scan stops, says which folder went away, and keeps every file it scanned before that. |
| `the drive ... is not connected` | A saved folder is on a drive or share that is not mounted. Connect it, then click **Scan** or **Round up**. |
| `No permission to use ...` | The folder's own permissions deny access. Fix them in Finder > Get Info > Sharing & Permissions. |
| A matched video was not trimmed | The log names the reason. A video macOS cannot play needs room in the destination for a [temporary copy](trim.md#videos-macos-cannot-play). |
| A trimmed video freezes or goes silent in VLC after skipping ahead | It was made with Vaquero 0.39.1 or earlier. Update Vaquero, then trim the original again. |
| `no frame of ... shows ...` | Nothing was written. The person is too small, turned away or not in the video; lower the threshold, or pick **Thorough** under **Finding the person** in **Settings**. |
| `no permission to add files to ...` | The destination cannot be written. Pick another destination. |
| The menu bar icon is missing | The menu bar is full: on a Mac with a notch, icons beyond it are hidden. Quit an app with a menu bar icon, or turn on **Show Vaquero in the Dock** in **Settings**. |
| No notification when a job finishes | Allow Vaquero in **System Settings > Notifications**, and check that **Notify me when a scan, copy, move or trim finishes in the background** is on in **Settings**. |
| **Open Vaquero at login** says it is waiting for approval | Click **Login Items** under it and turn on Vaquero. |
| `Vaquero is already open` | Only one copy runs at a time. Find it in the Dock or the menu bar. |
| Undo left some files alone | They changed after the copy or move, or their original is gone; each is noted in the log. Undo leaves them so nothing is lost. |
| `Something went wrong` | The details, with the full error, are in `vaquero.log`. See [Files](files.md). |
| `Round up not started` (`NOT STARTED: ... free and the files need ...`) | The destination cannot hold the matches and keep 1 GB free (a twentieth of a smaller disk). Nothing was moved or copied. Free space, pick another destination, or Move within the same drive. |
| `Round up stopped` (`STOPPED: ... cannot take more files`) | The destination is full or read-only. Free space or pick another destination, then click **Round up** again; files already done are not repeated. |
| `Round up stopped` (`STOPPED: ... is no longer available`) | The destination drive or share was disconnected. Reconnect it and click **Round up** again. |
| "Still finishing the current file" on close | A long video is mid-read. Close again a moment later. |
