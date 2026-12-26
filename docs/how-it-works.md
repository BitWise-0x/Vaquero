---
title: How it works
description: Face detection and recognition on your Mac, the face model, and performance.
---

## Privacy

Everything runs on your Mac. No photo, face or log leaves it. The network is used only to download the face model once and to check for updates.

## The scan

1. **Reference face**: every face in the reference photos is found and turned into an embedding, a list of numbers that describes a face. The person common to the photos is chosen, photos of anyone else are dropped, and the average of the rest is the reference face. See [Reference photos](reference-photos.md#how-the-person-is-chosen).
2. **Detection**: in each photo, or each sampled video frame, SCRFD finds every face and five landmarks (eyes, nose, mouth corners). When it finds none, it tries once more on the image with a border added, which catches faces that fill the frame.
3. **Recognition**: each face is aligned on its landmarks and embedded with ArcFace.
4. **Scoring**: a file's score is its best face's cosine similarity to the reference face. A video takes the best across its sampled frames: one every 30 seconds by default, at least 10 per video. Frames are scored as they decode, never the whole video at once.
5. **Copy or move**: files at or above the threshold are copied or moved when you click **Round up**.

## Trim

1. **Coarse pass**: one frame a second through the whole video (every 2 seconds or every half second, per Settings), each scored like a scan's frames. A frame counts when any face in it is at or above the threshold. Every frame is compared with the one before it, and a lone jump marks a camera cut. A picture that turns evenly, over up to three seconds, into a different scene or to or from black marks a fade.
2. **Changes of scene**: where more than a second before the first match or after the last would be kept, or more than one and a half samples of the coarse pass between two, a model trained to find changes of scene ([TransNet V2](https://github.com/soCzech/TransNetV2)) looks at 12 small pictures a second. It finds cuts between dark or similar shots, dissolves, wipes and other effects, and they end a stretch like any other cut or fade. A change after which the same picture is back, such as a flash, is ignored. Slow wipes can still be missed.
3. **Fine pass**: six frames a second, in the three seconds before the person appears and after they leave, or up to the camera cut or fade. With whole shots kept, around those shots instead, and with faceless shots kept, all of a gap of up to ten seconds between two; with whole shots off and no margin, around every coarse hit. A video up to a minute long gets the fine pass throughout.
4. **Sideways faces**: within three seconds of a match and in the same shot, a face up to 0.1 under the threshold also counts, but none below 0.25. A face that matched is followed from sample to sample as it turns, while it stays in about the same place and looks like the sample before, within the fine pass.
5. **Stretches**: hits no more than two samples apart join into one stretch, kept with a fraction of a second either side, plus up to ten seconds, or the time picked under **Keep the whole shot**, within its shot. A stretch never crosses a camera cut or a fade into a shot without the person. A fade between two shots that are both kept is kept too. Otherwise only the part of a fade where the face matches for half a second or more is kept. **Keep faceless shots in between** adds shots the fine pass covered without finding a face, where no more than ten seconds separates two shots of the person. With whole shots off, the margin from Settings is added instead (half a second by default), and stretches left less than a second apart in one shot are joined.
6. **Export**: AVFoundation encodes each stretch, cut on whole frames, as HEVC or H.264 at about the original's average bitrate or less (twice that for H.264 from a newer format), up to three at a time, then the sound, and joins them back to back as one continuous track without encoding again: video and audio only, with the original's capture date, location, title and file date. The parts are written in a hidden folder, and the video takes its real name only when complete. A part whose progress and file both stay still for a minute is started again, up to three times.

## Performance

The models run on the Neural Engine and GPU through Core ML. Files are read and decoded on four threads and the models run on two, ahead of the file being reported: reading, decoding and recognition overlap. The recognizer is compiled for Core ML once and kept for later scans, which load it in under half a second.

On an M1 Max, a scan of 12-megapixel JPEGs runs at about 40 photos a second. HEIC photos take longer to decode. Trimming an 88-minute 720p film with the person in half of it takes about ten minutes, and higher resolutions take longer; the fine pass and the export grow with how much the person appears.

Videos are decoded by the Mac's media engine. A scan decodes MKV videos, most AVI videos and any other the engine cannot read on the processor. Trim makes a [temporary copy](trim.md#videos-macos-cannot-play) of those that the engine can read, with FFmpeg in a separate process.

Folder listing reads each folder once, with no per-file lookups.

## The face model

Vaquero uses `buffalo_l`, a face model pack from [InsightFace](https://github.com/deepinsight/insightface), the open-source face analysis project.

| Pack | Files | Size | Recognizer |
|---|---|---|---|
| `buffalo_l` | `det_10g.onnx`, `w600k_r50.onnx` | 183 MB | ArcFace R50, WebFace600K |

On first launch, the app downloads `buffalo_l.zip`, unmodified, from Vaquero's own [model release](https://github.com/BitWise-0x/Vaquero/releases/tag/model-buffalo_l-1), falling back to InsightFace's [model-zoo](https://github.com/deepinsight/insightface/releases/tag/model-zoo) and [v0.7](https://github.com/deepinsight/insightface/releases/tag/v0.7) releases of the same file. The archive is checked against a pinned size and SHA-256, and the detector and recognizer against their own pinned SHA-256, before they are unpacked into `~/Library/Application Support/Vaquero/models/buffalo_l/`. Each launch checks the installed files against their pinned sizes and downloads a damaged pack again.

A failed download is tried again up to four times, waiting longer each time, and resumes where it stopped. Model and update downloads also resume after a quit or a cancel, and need no GitHub account.

A pack needs a detector (`det_*` or `scrfd*`) and a recognizer (`w600k*` or `glintr*`); other files are ignored.

The InsightFace pretrained models are licensed for non-commercial research use only. They are not part of Vaquero and not covered by its license.
