"""Lossless MKV fixture with explicit PTS and a literal subtitle ground truth."""
from fractions import Fraction
from pathlib import Path

CAPTIONS = [[], ["Hello, world!"], ["Hello, world!"], ["Wait!"], ["Wait?"], ["Wait?"], [],
            ["GO!"], [], ["Keep THIS line.", "And this one."], ["Keep THIS line.", "And this one."],
            [], ["Hello, world!"], [], ["Last subtitle."], ["Last subtitle."]]
CFR_PTS = [i * 40 for i in range(len(CAPTIONS))]
VFR_PTS = [0, 40, 100, 180, 220, 310, 350, 470, 510, 550, 630, 670, 750, 790, 900, 940]


def make_video(path, pts=CFR_PTS, codec="ffv1", second_fill="white"):
    import av
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    font_paths = ["/System/Library/Fonts/Supplemental/Arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"]
    font = ImageFont.truetype(next(p for p in font_paths if Path(p).exists()), 32)
    with av.open(str(path), "w") as out:
        stream = out.add_stream(codec, rate=25)
        stream.width, stream.height = 640, 360
        stream.pix_fmt = "yuv420p" if codec == "libx264" else "bgr0"
        if codec == "libx264":
            stream.options = {"crf": "18", "bf": "3", "b-adapt": "0"}
        stream.time_base = stream.codec_context.time_base = Fraction(1, 1000)
        for index, (timestamp, lines) in enumerate(zip(pts, CAPTIONS)):
            image = Image.new("RGB", (640, 360), (16, 20, 32))
            draw = ImageDraw.Draw(image)
            # A changing non-text pixel outside the subtitle band verifies frame identity.
            draw.rectangle((0, 0, 7, 7), fill=(index, index, index))
            for row, text in enumerate(lines):
                draw.text((320, 260 + 42*row), text, anchor="mt", font=font,
                          fill=second_fill if row else "white", stroke_width=1)
            frame = av.VideoFrame.from_ndarray(np.array(image), format="rgb24")
            frame.pts, frame.time_base = timestamp, Fraction(1, 1000)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return expected(pts)


def expected(pts):
    items = []
    for i, lines in enumerate(CAPTIONS):
        end = pts[i+1] if i+1 < len(pts) else pts[i]+40
        if lines:
            if items and items[-1][2] == lines and items[-1][1] == pts[i]:
                items[-1] = (items[-1][0], end, lines)
            else:
                items.append((pts[i], end, lines))
    return items


def make_station(path):
    """Compressed moving scene with an orange sign and one outlined subtitle."""
    import av
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    arial = "/System/Library/Fonts/Supplemental/Arial.ttf"
    font, sign = (ImageFont.truetype(arial, size) for size in (24, 23))
    rng = np.random.default_rng(126)
    scene = cv2.resize(rng.integers(10, 195, (20, 56, 3), dtype="uint8"),
                       (1240, 360), interpolation=cv2.INTER_CUBIC)
    text = "Don't miss the last train."
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=25)
        stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
        stream.options = {"crf": "20"}
        for i in range(90):
            image = Image.fromarray(scene[:, i*5:i*5+640])
            draw = ImageDraw.Draw(image)
            if 8 <= i < 26 or 46 <= i < 64:
                draw.rectangle((230, 245, 410, 279), fill=(34, 27, 19))
                draw.text((320, 253), "PLATFORM 4", anchor="mt", font=sign,
                          fill=(245, 151, 35), stroke_width=1, stroke_fill="black")
            if 34 <= i < 78:
                draw.text((320, 303), text, anchor="mt", font=font, fill=(235, 235, 235),
                          stroke_width=2, stroke_fill=(16, 16, 16))
            frame = av.VideoFrame.from_ndarray(np.array(image), format="rgb24")
            frame.pts, frame.time_base = i, Fraction(1, 25)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return [(1360, 3120, [text])]


def complete_transcription(folder, lines):
    """Supply known answers for integration checks, with no automated review claim."""
    import json
    from hardsublib import blind
    path = Path(folder) / "transcription.json"
    doc = json.loads(path.read_text())
    for item, text in zip(doc["items"], lines, strict=True):
        item.update(status="visible" if text else "none", lines=text)
    path.write_text(json.dumps(doc))
    return blind.reveal(folder)
