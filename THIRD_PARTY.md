# Third-party components

The archive contains CinemaMixer, its installer logic and its adapters. Players,
model weights, FFmpeg, Python and runtime wheels are obtained separately. Do
not redistribute an installed player directory as the project release.

## Audio separation

[Darius Petermann, Gordon Wichern, Zhong-Qiu Wang and Jonathan Le Roux,
The Cocktail Fork Problem](https://arxiv.org/abs/2110.09958).
[MERL implementation and checkpoint](https://github.com/merlresearch/cocktail-fork-separation)
and [upstream license](https://github.com/merlresearch/cocktail-fork-separation/blob/main/LICENSE.md).
[ONNX export and int8 compaction by audiojs](https://huggingface.co/audiojs/mrx).
The model card identifies the checkpoint as MIT and also describes the separate
terms of the Divide and Remaster training sources. No training material is
included in CinemaMixer.

MIT License

Copyright (c) 2023 Mitsubishi Electric Research Laboratories (MERL)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Optional runtime downloads at installation

See `tools/runtime_files.py` for filenames and SHA-256 values. Cached
downloads are verified again before use.

- [CPython 3.14.7 embeddable x64](https://www.python.org/downloads/release/python-3147/).
  [Python licenses](https://docs.python.org/3/license.html).
- [NumPy 2.4.4](https://pypi.org/project/numpy/2.4.4/) and the numerical
  libraries in its Windows wheel. See the installed dist-info notices.
- [ONNX Runtime 1.24.4](https://pypi.org/project/onnxruntime/1.24.4/).
  See the wheel's LICENSE and ThirdPartyNotices files.
- [imageio-ffmpeg 0.6.0](https://pypi.org/project/imageio-ffmpeg/0.6.0/)
  supplies a separate FFmpeg executable. For its build options and licensing
  run `ffmpeg.exe -version` and `ffmpeg.exe -L`. See [FFmpeg legal information](https://ffmpeg.org/legal.html).

## Players and interfaces

CinemaMixer uses Windows DirectShow interfaces, the VLC 3 module ABI and the
mpv C client API. The application icons and executables belong to their
respective projects. No player or SDK is bundled. This is an independent
project. See the adapter READMEs for the interfaces and upstream sources.
