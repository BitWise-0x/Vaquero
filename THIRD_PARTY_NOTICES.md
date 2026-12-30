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

## Codec and support libraries

OpenCV, PyAV and Pillow bring these along, also as separate libraries in `Contents/Frameworks`.

| License | Libraries |
|---|---|
| LGPL-2.0-or-later | [LAME](https://lame.sourceforge.io/) |
| LGPL-2.1-or-later | [FriBidi](https://github.com/fribidi/fribidi), [GLib](https://docs.gtk.org/glib/), [GnuTLS](https://gnutls.org/), [libbluray](https://www.videolan.org/developers/libbluray.html), [libintl](https://www.gnu.org/software/gettext/), [libsoxr](https://sourceforge.net/projects/soxr/), [libssh](https://www.libssh.org/), [libtasn1](https://www.gnu.org/software/libtasn1/) |
| LGPL-3.0 | [aribb24](https://code.videolan.org/jeeb/aribb24) |
| LGPL-3.0-or-later or GPL-2.0-or-later | [GMP](https://gmplib.org/), [libidn2](https://www.gnu.org/software/libidn/#libidn2), [libunistring](https://www.gnu.org/software/libunistring/), [Nettle](https://www.lysator.liu.se/~nisse/nettle/) |
| MPL-2.0 | [SRT](https://www.srtalliance.org/), [ZeroMQ](https://zeromq.org/) |
| Apache-2.0 | [Highway](https://github.com/google/highway), [Mbed TLS](https://www.trustedfirmware.org/projects/mbed-tls/), [OpenCORE AMR](https://opencore-amr.sourceforge.net/), [OpenSSL](https://openssl-library.org), [Tesseract](https://tesseract-ocr.github.io/) |
| BSD | [dav1d](https://code.videolan.org/videolan/dav1d), [Leptonica](http://www.leptonica.org/), [libaom](https://aomedia.googlesource.com/aom), [libarchive](https://www.libarchive.org), [libavif](https://github.com/AOMediaCodec/libavif), [libjxl](https://jpeg.org/jpegxl/index.html), [libogg](https://www.xiph.org/ogg/), [librist](https://code.videolan.org/rist/), [libsamplerate](https://github.com/libsndfile/libsamplerate), [libvmaf](https://github.com/Netflix/vmaf), [libvorbis](https://xiph.org/vorbis/), [libvpx](https://www.webmproject.org/code/), [libwebp](https://developers.google.com/speed/webp/), [LZ4](https://lz4.github.io/lz4/), [OpenEXR](https://www.openexr.com/) and [Imath](https://imath.readthedocs.io/en/latest/), [OpenJPEG](https://www.openjpeg.org/), [Opus](https://www.opus-codec.org/), [p11-kit](https://p11-glue.github.io/p11-glue/p11-kit.html), [PCRE2](https://www.pcre.org/), [rav1e](https://github.com/xiph/rav1e), [Snappy](https://google.github.io/snappy/), [Speex](https://speex.org/), [SVT-AV1](https://gitlab.com/AOMediaCodec/SVT-AV1), [Theora](https://www.theora.org/), [Zstandard](https://meta.github.io/zstd/) |
| MIT or ISC | [Brotli](https://github.com/google/brotli), [cJSON](https://github.com/DaveGamble/cJSON), [Fontconfig](https://www.freedesktop.org/wiki/Software/fontconfig/), [GIFLIB](https://giflib.sourceforge.net/), [Graphite2](https://graphite.sil.org/), [HarfBuzz](https://github.com/harfbuzz/harfbuzz), [libass](https://github.com/libass/libass), [libdeflate](https://github.com/ebiggers/libdeflate), [libsodium](https://libsodium.org/), [Little CMS](https://www.littlecms.com/), [X11 and XCB](https://www.x.org/) |
| zlib | [libunibreak](https://github.com/adah1972/libunibreak), [SDL 2](https://www.libsdl.org/), [zlib-ng](https://github.com/zlib-ng/zlib-ng) |
| Their own | [FreeType](https://www.freetype.org/) (FTL), [libb2](https://blake2.net/) (CC0-1.0), [libjpeg-turbo](https://www.libjpeg-turbo.org/) (IJG, BSD-3-Clause and zlib), [libpng](https://www.libpng.org/pub/png/libpng.html) (libpng-2.0), [LibTIFF](https://libtiff.gitlab.io/libtiff/) (libtiff), [XZ Utils](https://tukaani.org/xz/) (0BSD), [zimg](https://github.com/sekrit-twc/zimg) (WTFPL) |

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
