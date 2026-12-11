# Third-party notices

This repository's own code is MIT (see [`LICENSE`](LICENSE)).

It does **not vendor** any third-party code. But at setup time it fetches one component, and at
runtime it installs and drives several others. Those keep their own licenses — please review them
before redistributing binaries or using this project commercially.

## Fetched at setup time

| Component | License | What we do with it |
|---|---|---|
| [YaoFANGUK/video-subtitle-extractor](https://github.com/YaoFANGUK/video-subtitle-extractor) | Apache-2.0 | Setup patches CLI compatibility and dispatches Accurate mode to the local exhaustive adapter. Extraction runs in a subprocess. |

Because this is fetched rather than vendored, this repository contains none of its source. The
downloaded copy is a separate work, governed by its own Apache-2.0 terms.

## Installed and used at runtime

The optional macOS deep pass uses [PyObjC](https://github.com/ronaldoussoren/pyobjc) to call the system Vision framework. The optional third reader uses [tesserocr](https://github.com/sirfz/tesserocr) to run [Tesseract](https://github.com/tesseract-ocr/tesseract). `setup --deep --tesseract` downloads the [English trained data](https://github.com/tesseract-ocr/tessdata_best/tree/e12c65a915945e4c28e237a9b52bc4a8f39a0cec) separately. PyAV provides frame decoding and timestamps.

| Component | License | Notes |
|---|---|---|
| [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) / [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) (PP-OCRv5) | Apache-2.0 | Local text detection and recognition. Installed into the workdir's virtualenv. |
| VideoSubFinder | GNU GPL | Shipped inside the component above; invoked as a **separate executable**, not linked. |
| [ffmpeg](https://ffmpeg.org/) (via [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)) | LGPL / GPL depending on the build | Frame probing and extraction. |

## A note on the GPL component

VideoSubFinder is invoked as an external process over a process boundary, and no GPL code is linked
into this project. That is the usual reason this repository can remain MIT. If you intend to
redistribute a bundled binary build, get your own legal read — the situation changes the moment you
ship the binaries together.
