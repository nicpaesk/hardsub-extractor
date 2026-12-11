"""Local OCR engines for the optional macOS second pass."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile
import urllib.request

from . import accurate
from .paths import engine_dir

PRIMARY = ("paddle", "vision")
ENGINES = (*PRIMARY, "tesseract")
TESS_REF = "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
TESS_SHA = "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba"


def install(python, workdir, index=None, skip=False, tesseract=False):
    """Only setup downloads dependencies or weights. Runtime is offline."""
    if not skip:
        subprocess.run([str(python), "-m", "pip", "install", "--only-binary=:all:",
                        "pyobjc-framework-Vision", *(["tesserocr==2.13.0"] if tesseract else []),
                        *(["--index-url", index] if index else [])], check=True)
        freeze = subprocess.check_output([str(python), "-m", "pip", "freeze"])
        (workdir / "requirements-installed.txt").write_bytes(freeze)
    if not tesseract:
        subprocess.run([str(python), "-c", "import Vision"], check=True)
        return
    subprocess.run([str(python), "-c", "import Vision, tesserocr; print(tesserocr.tesseract_version())"],
                   check=True)
    target = workdir / "tessdata/eng.traineddata"
    if target.exists() and sha256(target.read_bytes()).hexdigest() == TESS_SHA:
        return
    target.parent.mkdir(exist_ok=True)
    url = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/{TESS_REF}/eng.traineddata"
    with urllib.request.urlopen(url, timeout=300) as response:
        payload = response.read()
    if sha256(payload).hexdigest() != TESS_SHA:
        raise RuntimeError("English Tesseract model checksum failed")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / target.name
        path.write_bytes(payload)
        path.replace(target)


def vision_reader():
    import Vision as V
    import objc
    from Foundation import NSData, NSDictionary, NSArray
    import cv2

    def recognize(image):
        with objc.autorelease_pool():
            ok, png = cv2.imencode(".png", image)
            if not ok:
                raise RuntimeError("Vision PNG encoding failed")
            data = NSData.dataWithBytes_length_(png.tobytes(), png.nbytes)
            handler = V.VNImageRequestHandler.alloc().initWithData_options_(data, NSDictionary.dictionary())
            request = V.VNRecognizeTextRequest.alloc().init()
            request.setRecognitionLevel_(V.VNRequestTextRecognitionLevelAccurate)
            request.setRecognitionLanguages_(["en-US"])
            request.setUsesLanguageCorrection_(False)
            ok, error = handler.performRequests_error_(NSArray.arrayWithObject_(request), None)
            if not ok or error is not None or request.results() is None:
                reason = error or "no results returned by macOS"
                raise RuntimeError(f"Apple Vision failed ({reason}). Check macOS Vision access.")
            return [str(c.string()) for box in request.results() for c in box.topCandidates_(1)]

    return recognize


def tesseract_reader(workdir, stack):
    from PIL import Image
    import tesserocr as tess

    path = workdir / "tessdata/eng.traineddata"
    if not path.is_file() or sha256(path.read_bytes()).hexdigest() != TESS_SHA:
        raise RuntimeError("Missing or incorrect English model. Run setup --deep --tesseract.")
    api = stack.enter_context(tess.PyTessBaseAPI(path=str(path.parent), lang="eng",
                              oem=tess.OEM.LSTM_ONLY, psm=tess.PSM.SINGLE_BLOCK))

    def recognize(image):
        api.SetImage(Image.fromarray(image[:, :, ::-1].copy()))
        return api.GetUTF8Text().rstrip("\r\n").splitlines()

    return recognize, tess.tesseract_version().splitlines()[0]


def parallel_read(pool, engines, image):
    """Submit every engine before waiting. A failed reading cannot count as a blank."""
    jobs = {name: pool.submit(reader, image) for name, reader in engines.items()}
    result = {}
    for name, job in jobs.items():
        try:
            result[name] = job.result()
        except Exception as exc:
            raise RuntimeError(f"{name} OCR failed, no fallback: {exc}") from exc
    return result


def readers(workdir, names, stack, limit):
    if not names or set(names) - set(ENGINES) or len(set(names)) != len(names):
        raise ValueError(f"Choose distinct local engines from {ENGINES}")
    engines, models = {}, {}
    if "paddle" in names:
        paddle = accurate.ServerOCR(engine_dir(workdir) / "backend/models/V5", limit)
        engines["paddle"] = lambda image: paddle(image)[0]
        models["paddle"] = paddle.description
    if "vision" in names:
        engines["vision"] = vision_reader()
        models["vision"] = dict(level="accurate", language="en-US", correction=False, device="OS managed")
    if "tesseract" in names:
        engines["tesseract"], version = tesseract_reader(workdir, stack)
        models["tesseract"] = dict(version=version, language="eng", model=TESS_REF, device="cpu",
                                   role="advisory only")
    pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(engines)))
    print(f"[refine] concurrent OCR engines={models} fallback=disabled")
    return lambda image: parallel_read(pool, engines, image), models
