"""kimark: machine-readable "AI-generated" marking for audio and images (EU AI Act, Art. 50(2)).

Two layers, as the EU Code of Practice on marking AI-generated content suggests:

  1. Metadata inside the file: IPTC "DigitalSourceType = trainedAlgorithmicMedia" as XMP
     (images: JPEG/WebP/PNG/AVIF, MP3: XMP in an ID3 PRIV frame) plus plain-text ID3 fields.
     This is what Google, Meta, Adobe and others read.
  2. An inaudible / invisible watermark in the content itself that survives when the metadata is stripped:
     audio with AudioSeal (Meta, MIT license), images with TrustMark (Adobe, MIT license).

The metadata layer needs only the Python standard library (Pillow for images other than JPEG).
The watermarks need torch and are optional extras. If a watermark library is missing or fails, a warning is
logged and the file is still written with metadata, so no job ever fails because of the marking.

Command line:
    kimark mark  speech.mp3 picture.jpg --tool "My TTS (model xy)"     # add --watermark for layer 2
    kimark check speech.mp3 picture.jpg
"""
from __future__ import annotations

import argparse
import logging
import struct
import subprocess
import sys
from xml.sax.saxutils import quoteattr, escape

__version__ = "1.0.0"
log = logging.getLogger("kimark")

SOURCE_TYPE = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
NOTE = "KI-generiert / AI-generated (Art. 50 EU AI Act)"
DEFAULT_TOOL = "AI system"
AUDIO_BITS = 0x4B49          # "KI" as the 16-bit message in the AudioSeal watermark
IMAGE_MESSAGE = "KI-gen"      # message in the TrustMark watermark (BCH_5: at most 8 characters)
JPEG_XMP_HEAD = b"http://ns.adobe.com/xap/1.0/\x00"
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac")


# ---------------------------------------------------------------- metadata

def xmp(tool: str = DEFAULT_TOOL, site: str = "") -> bytes:
    """XMP packet carrying the IPTC statement "created by a trained AI model".

    tool: name of the generating system (goes to xmp:CreatorTool), site: optional credit line."""
    credit = f"\n    photoshop:Credit={quoteattr(site)}" if site else ""
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        f'    Iptc4xmpExt:DigitalSourceType="{SOURCE_TYPE}"\n'
        f'    xmp:CreatorTool={quoteattr(tool)}{credit}>\n'
        f'   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">{escape(NOTE)}</rdf:li></rdf:Alt></dc:description>\n'
        '  </rdf:Description>\n'
        ' </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>'
    ).encode("utf-8")


def _frame(fid: str, data: bytes) -> bytes:
    return fid.encode("ascii") + struct.pack(">I", len(data)) + b"\x00\x00" + data


def _text(s: str) -> bytes:
    """ID3v2.3 text: Latin-1 if it fits, otherwise UTF-16 with BOM."""
    try:
        return b"\x00" + s.encode("latin-1")
    except UnicodeEncodeError:
        return b"\x01" + s.encode("utf-16")


def _txxx(desc: str, value: str) -> bytes:
    return _frame("TXXX", b"\x00" + desc.encode("latin-1") + b"\x00" + value.encode("latin-1", "replace"))


def _strip_id3(data: bytes) -> bytes:
    while data[:3] == b"ID3" and len(data) > 10:
        size = (data[6] & 0x7F) << 21 | (data[7] & 0x7F) << 14 | (data[8] & 0x7F) << 7 | (data[9] & 0x7F)
        data = data[10 + size + (10 if data[5] & 0x10 else 0):]
    return data


def mark_mp3(data: bytes, tool: str = DEFAULT_TOOL, title: str = "", site: str = "") -> bytes:
    """Puts an ID3v2.3 tag with the AI statement in front of the MP3 data. The audio itself is not touched.

    Note: an existing ID3v2 tag is replaced, so pass `title` if you want to keep one."""
    frames = b""
    if title:
        frames += _frame("TIT2", _text(title))
    frames += _frame("TSSE", _text(tool))
    frames += _frame("COMM", b"\x00eng\x00" + NOTE.encode("latin-1"))
    frames += _txxx("AI_GENERATED", "true")
    frames += _txxx("DIGITAL_SOURCE_TYPE", SOURCE_TYPE)
    frames += _txxx("AI_SYSTEM", tool)
    frames += _frame("PRIV", b"XMP\x00" + xmp(tool, site))
    n = len(frames)
    head = b"ID3\x03\x00\x00" + bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    return head + frames + _strip_id3(data)


def save_image(img, target, fmt: str | None = None, tool: str = DEFAULT_TOOL, site: str = "", **kw) -> None:
    """Like Pillow's `img.save(target, fmt, **kw)`, but with the AI statement as XMP (JPEG, WebP, PNG, AVIF)."""
    packet = xmp(tool, site)
    f = (fmt or str(target).rsplit(".", 1)[-1]).upper().replace("JPG", "JPEG")
    if f == "PNG":
        from PIL.PngImagePlugin import PngInfo
        info = kw.pop("pnginfo", None) or PngInfo()
        info.add_itxt("XML:com.adobe.xmp", packet.decode("utf-8"))
        kw["pnginfo"] = info
    elif f in ("JPEG", "WEBP", "AVIF"):
        kw["xmp"] = packet
    else:
        log.warning("%s: no XMP support for format %s, saved without metadata", target, f)
    img.save(target, fmt, **kw)


def jpeg_add_xmp(data: bytes, tool: str = DEFAULT_TOOL, site: str = "") -> bytes:
    """Adds the XMP statement to a finished JPEG without recompressing it (e.g. after ffmpeg or a resize service).

    Returns the data unchanged if it is not a JPEG or is already marked."""
    if data[:2] != b"\xff\xd8" or SOURCE_TYPE.encode() in data[:65536]:
        return data
    pos = 2
    while data[pos:pos + 2] == b"\xff\xe0":          # insert after JFIF (APP0)
        pos += 2 + struct.unpack(">H", data[pos + 2:pos + 4])[0]
    body = JPEG_XMP_HEAD + xmp(tool, site)
    return data[:pos] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + data[pos:]


def has_metadata(data: bytes) -> bool:
    """True if the file bytes carry the IPTC "trainedAlgorithmicMedia" statement."""
    return SOURCE_TYPE.encode() in data


# ---------------------------------------------------------------- audio watermark (AudioSeal)

_audio = {}


def _audioseal(kind: str):
    if kind not in _audio:
        import torch
        from audioseal import AudioSeal
        torch.set_grad_enabled(False)
        _audio[kind] = (AudioSeal.load_generator("audioseal_wm_16bits") if kind == "gen"
                        else AudioSeal.load_detector("audioseal_detector_16bits")).eval()
    return _audio[kind]


def _eager():
    """AudioSeal calls torch.compile internally: that costs ~20 s per new input length. Eager mode avoids it."""
    import contextlib
    import torch
    stance = getattr(getattr(torch, "compiler", None), "set_stance", None)
    return stance("force_eager") if stance else contextlib.nullcontext()


def watermark_audio(wav, sr: int):
    """Adds the inaudible AudioSeal watermark to mono audio (float32, -1…1). Runs on the CPU in 30 s chunks.

    Returns the input unchanged (and logs a warning) if AudioSeal is not available."""
    try:
        import numpy as np
        import torch
        import torchaudio.functional as AF
        gen = _audioseal("gen")
        msg = torch.tensor([[int(b) for b in format(AUDIO_BITS, "016b")]])
        out = np.array(wav, dtype=np.float32, copy=True)
        step = sr * 30
        with torch.inference_mode(), _eager():
            for a in range(0, len(out), step):
                x = torch.from_numpy(out[a:a + step])[None, None]
                if x.shape[-1] < sr // 10:
                    continue
                x16 = x if sr == 16000 else AF.resample(x, sr, 16000)
                wm = gen.get_watermark(x16, 16000, message=msg)
                if sr != 16000:
                    wm = AF.resample(wm, 16000, sr)
                wm = wm[0, 0, :x.shape[-1]].numpy()
                out[a:a + len(wm)] += wm
        return np.clip(out, -1.0, 1.0)
    except Exception as e:  # noqa: BLE001
        log.warning("audio watermark skipped: %s", str(e)[:200])
        return wav


def detect_audio(wav, sr: int) -> tuple[float, bool]:
    """(probability that the watermark is present, message "KI" matches in at least 14 of 16 bits)."""
    import torch
    import torchaudio.functional as AF
    x = torch.from_numpy(wav)[None, None]
    if sr != 16000:
        x = AF.resample(x, sr, 16000)
    with torch.inference_mode(), _eager():
        prob, msg = _audioseal("det").detect_watermark(x[..., :16000 * 120], 16000)
    # The detection itself is what counts; the 16-bit message can lose a bit after heavy MP3 compression
    want = format(AUDIO_BITS, "016b")
    hits = sum(str(int(v > 0.5)) == w for v, w in zip(msg[0], want))
    return float(prob), hits >= 14


# ---------------------------------------------------------------- image watermark (TrustMark)

_image = {}


def _trustmark():
    if "tm" not in _image:
        from trustmark import TrustMark
        _image["tm"] = TrustMark(verbose=False, model_type="Q", encoding_type=TrustMark.Encoding.BCH_5,
                                 device="cpu", loadRemover=False)
    return _image["tm"]


def watermark_image(img):
    """Adds the invisible TrustMark watermark to a PIL image (variant Q: tuned for image quality).

    Returns the input unchanged (and logs a warning) if TrustMark is not available."""
    try:
        return _trustmark().encode(img.convert("RGB"), IMAGE_MESSAGE, MODE="text")
    except Exception as e:  # noqa: BLE001
        log.warning("image watermark skipped: %s", str(e)[:200])
        return img


def detect_image(img) -> tuple[bool, str]:
    """(our watermark found, decoded message if any watermark was found)."""
    secret, present, _ = _trustmark().decode(img.convert("RGB"), MODE="text")
    return bool(present) and secret == IMAGE_MESSAGE, secret if present else ""


# ---------------------------------------------------------------- files

def _ffmpeg(args: list[str], data: bytes | None = None) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", *args], input=data, capture_output=True, check=True).stdout


def mark_file(path: str, out: str | None = None, tool: str = DEFAULT_TOOL, site: str = "", title: str = "",
              watermark: bool = False) -> str:
    """Marks one file and returns the path written (`out`, or the file itself).

    MP3 and JPEG get their metadata without re-encoding. Other images are re-saved with Pillow.
    With watermark=True the content is decoded, watermarked and encoded again (MP3: mono, 48 kHz, 128 kbit/s via
    ffmpeg; for stereo or other settings use watermark_audio() in your own pipeline before encoding)."""
    out = out or path
    low = path.lower()
    if low.endswith(".mp3"):
        data = open(path, "rb").read()
        if watermark:
            import numpy as np
            sr = 48000           # a multiple of AudioSeal's 16 kHz: at 44.1 kHz the watermark survives MP3 poorly
            wav = np.frombuffer(_ffmpeg(["-i", path, "-f", "f32le", "-ar", str(sr), "-ac", "1", "-"]), dtype=np.float32)
            wav = np.asarray(watermark_audio(wav, sr), dtype=np.float32)
            data = _ffmpeg(["-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-b:a", "128k", "-f", "mp3", "-"],
                           wav.tobytes())
        open(out, "wb").write(mark_mp3(data, tool, title, site))
    elif low.endswith((".jpg", ".jpeg")) and not watermark:
        data = open(path, "rb").read()               # read first: `out` may be the same file
        open(out, "wb").write(jpeg_add_xmp(data, tool, site))
    elif low.endswith((".jpg", ".jpeg", ".png", ".webp", ".avif")):
        from PIL import Image
        img = Image.open(path)
        img.load()
        kw = {"quality": 92} if low.endswith((".jpg", ".jpeg", ".webp", ".avif")) else {}
        save_image(watermark_image(img) if watermark else img, out, tool=tool, site=site, **kw)
    else:
        raise ValueError(f"{path}: unsupported file type (mp3, jpg, png, webp, avif)")
    return out


def check(path: str) -> str:
    """One-line report for a file: metadata present? watermark detected?"""
    data = open(path, "rb").read()
    meta = has_metadata(data)
    low = path.lower()
    wm = "not checked"
    try:
        if low.endswith(AUDIO_EXT):
            import numpy as np
            raw = _ffmpeg(["-i", path, "-t", "120", "-f", "f32le", "-ar", "16000", "-ac", "1", "-"])
            prob, ok = detect_audio(np.frombuffer(raw, dtype=np.float32).copy(), 16000)
            wm = f"{'yes' if prob > 0.5 and ok else 'no'} ({prob:.0%})"
        else:
            from PIL import Image
            ok, secret = detect_image(Image.open(path))
            wm = "yes" if ok else f"no{' (foreign: ' + secret + ')' if secret else ''}"
    except ImportError as e:
        wm = f"cannot check here ({e.name} not installed)"
    except Exception as e:  # noqa: BLE001
        wm = f"check failed ({str(e)[:80]})"
    return f"{path}: metadata {'yes' if meta else 'NO'}, watermark {wm}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kimark", description="Mark audio and images as AI-generated (EU AI Act Art. 50) "
                                                            "with metadata and an optional watermark, or check files.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mark", help="add the AI-generated statement to files (in place unless -o is given)")
    m.add_argument("files", nargs="+")
    m.add_argument("-o", "--out", help="output file (only with a single input file)")
    m.add_argument("--tool", default=DEFAULT_TOOL, help='name of the generating system, e.g. "Acme TTS (model xy)"')
    m.add_argument("--site", default="", help="optional credit line, e.g. your domain")
    m.add_argument("--title", default="", help="title for the ID3 tag (MP3 only)")
    m.add_argument("--watermark", action="store_true", help="also embed the inaudible/invisible watermark (re-encodes)")
    c = sub.add_parser("check", help="report metadata and watermark for files")
    c.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    if a.cmd == "check":
        for p in a.files:
            print(check(p))
        return 0
    if a.out and len(a.files) > 1:
        ap.error("-o/--out works with a single input file only")
    for p in a.files:
        print("marked:", mark_file(p, a.out, a.tool, a.site, a.title, a.watermark))
    return 0


if __name__ == "__main__":
    sys.exit(main())
