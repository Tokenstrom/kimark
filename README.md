# kimark

Mark AI-generated audio and images as AI-generated, in a way machines can read.

Article 50(2) of the EU AI Act asks providers of generative AI systems to mark their output as artificially generated in a machine-readable, detectable form. `kimark` is the small Python module we wrote for that at [Tokenstrom](https://tokenstrom.com), where every generated voice clip, podcast episode and wallpaper passes through it. "KI" is German for "AI".

It writes two layers:

| Layer | Audio | Images | Survives |
|---|---|---|---|
| **Metadata** | ID3 tag with plain-text fields and an XMP packet | XMP packet (JPEG, PNG, WebP, AVIF) | copying and downloading; lost when a platform strips metadata |
| **Watermark** (optional) | [AudioSeal](https://github.com/facebookresearch/audioseal), inaudible | [TrustMark](https://github.com/adobe/trustmark), invisible | re-encoding, resizing and stripped metadata |

The metadata uses the IPTC value `DigitalSourceType = trainedAlgorithmicMedia`, the field that Google, Meta and Adobe read to show "AI-generated" labels.

The metadata layer has no dependencies beyond the Python standard library (Pillow for images other than JPEG). The watermarks need PyTorch and are optional. If a watermark library is missing or fails, `kimark` logs a warning and still writes the metadata, so a job never fails because of the marking.

## Install

```bash
pip install git+https://github.com/tokenstrom/kimark                      # metadata only
pip install "kimark[image] @ git+https://github.com/tokenstrom/kimark"    # + Pillow for PNG/WebP/AVIF
pip install "kimark[audio-watermark,image-watermark] @ git+https://github.com/tokenstrom/kimark"   # + watermarks (PyTorch)
```

Or copy `kimark.py` into your project. It is a single file.

Audio watermarking and checking audio files also need `ffmpeg` on the PATH.

## Command line

```bash
# Add metadata. MP3 and JPEG are not re-encoded, the audio and pixels stay bit-identical.
kimark mark speech.mp3 cover.jpg --tool "Acme TTS (model xy)" --site example.org

# Also embed the watermark. This decodes and re-encodes the file.
kimark mark speech.mp3 picture.png --tool "Acme TTS (model xy)" --watermark

# Write to a new file instead of in place
kimark mark picture.jpg -o marked.jpg --tool "Acme Image"

# Check files
kimark check speech.mp3 picture.png
# speech.mp3: metadata yes, watermark yes (100%)
# picture.png: metadata yes, watermark yes
```

`--tool` is the name of the generating system and goes into `xmp:CreatorTool` and the ID3 fields. `--site` is an optional credit line.

## In Python

Put it at the end of your generation pipeline, right before the file is written:

```python
import kimark

# Audio: watermark the samples (mono float32, -1…1), encode, then add the ID3 tag
wav = kimark.watermark_audio(wav, sample_rate)
mp3 = encode_to_mp3(wav)                       # your encoder
mp3 = kimark.mark_mp3(mp3, tool="Acme TTS", title="Episode 12", site="example.org")

# Images: watermark the PIL image, then save with XMP
img = kimark.watermark_image(img)
kimark.save_image(img, "out.webp", tool="Acme Image", quality=90)

# A JPEG that some other program already wrote (ffmpeg, a resize service): add XMP without recompressing
data = kimark.jpeg_add_xmp(open("out.jpg", "rb").read(), tool="Acme Image")

# Detection
prob, ok = kimark.detect_audio(wav16k, 16000)   # probability, message matches
ok, message = kimark.detect_image(img)
```

## What gets written

MP3 (ID3v2.3):

| Field | Value |
|---|---|
| `TXXX:AI_GENERATED` | `true` |
| `TXXX:DIGITAL_SOURCE_TYPE` | `http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia` |
| `TXXX:AI_SYSTEM`, `TSSE` | the `--tool` name |
| `COMM` | `KI-generiert / AI-generated (Art. 50 EU AI Act)` |
| `PRIV:XMP` | the same XMP packet that images get |

Images (XMP): `Iptc4xmpExt:DigitalSourceType`, `xmp:CreatorTool`, `dc:description` and, with `--site`, `photoshop:Credit`.

Watermarks: AudioSeal carries the 16-bit message `0x4B49` ("KI"), TrustMark the text `KI-gen`. Both are constants at the top of `kimark.py`. If you change them, `kimark check` looks for your values.

## What we measured

On a 12-second speech clip, watermarked and then encoded to MP3:

| Sample rate | 64 kbit/s | 128 kbit/s | 192 kbit/s |
|---|---|---|---|
| 16 kHz | detected (100%) | detected (100%) | detected (100%) |
| 24 kHz | detected (99.9%) | detected (99.9%) | detected (99.9%) |
| 48 kHz | detected (100%) | detected (100%) | detected (100%) |
| 44.1 kHz | weak (75%) | weak (73%) | weak (77%) |

AudioSeal works at 16 kHz internally, and the watermark is resampled to your rate. At 44.1 kHz, which is not a multiple of 16 kHz, detection after MP3 encoding dropped clearly in our test. Use 16, 24 or 48 kHz if you can. The command line tool encodes at 48 kHz for this reason.

The image watermark was detected in JPEG (quality 92), PNG and WebP output of a 1200×630 test image.

## Limits

- This is not C2PA. There is no signed manifest and no proof of who created a file. It states "an AI model made this" and nothing more.
- Metadata is easy to remove, and many platforms strip it on upload. That is what the watermark layer is for.
- Watermarks are robust against normal processing, not against someone who sets out to remove them.
- Audio metadata is implemented for MP3 only. Text and video are not covered.
- `mark_mp3` replaces an existing ID3v2 tag. Pass `title` if you need one.
- Whether this is enough for your legal obligations depends on your case. This is a tool, not legal advice.

## Tests

```bash
python -m unittest
```

## License

MIT. AudioSeal and TrustMark are separate projects under their own MIT licenses.

---

**Deutsch:** `kimark` kennzeichnet KI-erzeugte Audiodateien und Bilder maschinenlesbar nach Art. 50 Abs. 2 der KI-Verordnung: Metadaten (IPTC/XMP, ID3) plus optional ein unhörbares bzw. unsichtbares Wasserzeichen. Wir nutzen es bei [Tokenstrom](https://tokenstrom.de) für jede vorgelesene Datei, jede Podcast-Folge und jedes KI-Hintergrundbild. Keine Rechtsberatung.
