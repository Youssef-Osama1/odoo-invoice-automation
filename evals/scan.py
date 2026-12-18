import io
import random
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image, ImageFilter

SCAN_DPI = 150


@dataclass(frozen=True)
class ScanLook:
    angle: float
    noise: float
    blur: float


def scan_look(seed: str) -> ScanLook:
    rng = random.Random(seed)
    return ScanLook(
        angle=rng.uniform(-1.5, 1.5),
        noise=rng.uniform(0.04, 0.10),
        blur=rng.choice((0.0, 0.4, 0.7)),
    )


def scan_page(page: Image.Image, look: ScanLook) -> Image.Image:
    gray = page.convert("L")
    tilted = gray.rotate(look.angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    noise = Image.effect_noise(tilted.size, 40).point(lambda value: min(255, value + 90))
    noisy = Image.blend(tilted, noise, look.noise)
    return noisy.filter(ImageFilter.GaussianBlur(look.blur)) if look.blur else noisy


def scan(data: bytes, seed: str) -> bytes:
    look = scan_look(seed)
    document = pdfium.PdfDocument(data)
    pages = [scan_page(page.render(scale=SCAN_DPI / 72).to_pil(), look) for page in document]
    document.close()
    output = io.BytesIO()
    pages[0].save(output, format="PDF", resolution=SCAN_DPI, save_all=True, append_images=pages[1:])
    return output.getvalue()
