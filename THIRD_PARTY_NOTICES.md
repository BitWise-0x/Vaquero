# Third-party notices

Vaquero is MIT licensed (see `LICENSE`). The app bundles the libraries below, each under its own license.

| Component | License | Source |
|---|---|---|
| Python 3.12 | PSF License | https://www.python.org/ |
| Qt 6 and PySide6 | LGPL-3.0 | https://www.qt.io/ · https://wiki.qt.io/Qt_for_Python |
| ONNX Runtime | MIT | https://github.com/microsoft/onnxruntime |
| TransNet V2, the scene change model | MIT, © 2020 Tomáš Souček | https://github.com/soCzech/TransNetV2 |
| OpenCV (opencv-python-headless) | Apache-2.0 | https://github.com/opencv/opencv-python |
| PyAV | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| FFmpeg 7.1, bundled with OpenCV | GPL-3.0-or-later | https://ffmpeg.org/ |
| FFmpeg 9.1, bundled with PyAV | LGPL-3.0-or-later | https://ffmpeg.org/ |
| x264, bundled with both | GPL-2.0-or-later | https://www.videolan.org/developers/x264.html |
| x265, bundled with both | GPL-2.0-or-later | https://bitbucket.org/multicoreware/x265_git |
| Rubber Band, bundled with OpenCV | GPL-2.0-or-later | https://github.com/breakfastquay/rubberband |
| vid.stab, bundled with OpenCV | GPL-2.0-or-later | https://github.com/georgmartius/vid.stab |
| NumPy | BSD-3-Clause | https://numpy.org/ |
| pi-heif | BSD-3-Clause | https://github.com/bigcat88/pillow_heif |
| libheif | LGPL-3.0 | https://github.com/strukturag/libheif |
| libde265 | LGPL-3.0 | https://github.com/strukturag/libde265 |
| Pillow | MIT-CMU | https://python-pillow.org/ |
| PyObjC | MIT | https://github.com/ronaldoussoren/pyobjc |

Qt, PySide6, FFmpeg, x264, x265, Rubber Band, vid.stab, libheif and libde265 are linked dynamically and ship as separate libraries inside `Vaquero.app/Contents/Frameworks`, so they can be replaced with other builds of the same version. Their source code is available from the links above.

## Scene change model

`transnetv2.onnx` holds the published weights of [TransNet V2](https://github.com/soCzech/TransNetV2) in the ONNX format.

> MIT License
>
> Copyright (c) 2020 Tomáš Souček
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## Face model

The face model (`buffalo_l`: SCRFD detection and ArcFace recognition) is not part of Vaquero and is not covered by its license. The app downloads it on first launch from Vaquero's model release, an unmodified copy of the [InsightFace](https://github.com/deepinsight/insightface) project's release, or from InsightFace's release directly. InsightFace's code is MIT licensed; its pretrained models are licensed for non-commercial research use only.
