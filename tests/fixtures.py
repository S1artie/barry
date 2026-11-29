# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent test-only symbol rendering and geometry fixtures."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageFilter

L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
G = ("0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111")
R = ("1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100")
PARITY = (0x00, 0x0B, 0x0D, 0x0E, 0x13, 0x19, 0x1C, 0x15, 0x16, 0x1A)


def hanxin_app_witnesses(*case_ids):
    """Render authenticated Zint/BWIPP matrices without a scanner or writer dependency."""
    spec = Path(__file__).with_name("fixtures") / "hanxin_app_witnesses.json"

    def banks():
        for witness in json.loads(spec.read_text(encoding="utf-8"))["witnesses"]:
            if case_ids and witness["case_id"] not in case_ids:
                continue
            size = witness["dimension"]
            packed = bytes.fromhex(witness["matrix_hex"])
            modules = bytes((packed[i // 8] >> (7 - i % 8)) & 1 for i in range(size * size))
            if hashlib.sha256(modules).hexdigest() != witness["modules_sha256"]:
                raise ValueError(f"changed Han Xin writer matrix: {witness['case_id']}")
            yield witness, size, modules
        bwipp_ids = ("gs1-bwipp-04", "gs1-bwipp-14")
        if case_ids and not set(case_ids).intersection(bwipp_ids):
            return
        oracle = Path(__file__).with_name("barry_testdata") / "hanxin-bwipp.json"
        for row in json.loads(oracle.read_text(encoding="utf-8"))["rows"]:
            if row["id"] not in bwipp_ids or case_ids and row["id"] not in case_ids:
                continue
            size = row["version"] * 2 + 21
            matrix = row["matrix"].encode("ascii")
            if len(matrix) != size * size or hashlib.sha256(matrix).hexdigest() != row["matrix_sha256"]:
                raise ValueError(f"changed Han Xin writer matrix: {row['id']}")
            yield {**row, "case_id": row["id"], "inverted": False}, size, bytes(m - 48 for m in matrix)

    for witness, size, modules in banks():
        pitch, quiet = 6, 3
        edge, far = quiet * pitch, (quiet + size) * pitch
        frame_size = far + edge
        background, foreground = (0, 255) if witness["inverted"] else (255, 0)
        with Image.frombytes("L", (size, size), modules.translate(bytes([background, foreground]) + bytes(254))) as matrix:
            with matrix.resize((size * pitch, size * pitch), Image.Resampling.NEAREST) as body:
                frame = Image.new("L", (frame_size, frame_size), background)
                frame.paste(body, (edge, edge))
        yield witness, frame, [edge, edge, far, edge, far, far, edge, far]


def encode(text: str, *, validate: bool = True) -> str:
    if len(text) != 13 or any(c not in "0123456789" for c in text):
        raise ValueError("13 ASCII digits required")
    if validate and sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(text)) % 10:
        raise ValueError("invalid checksum")
    parity = PARITY[int(text[0])]
    left = "".join((G if parity & (1 << (5 - i)) else L)[int(text[i + 1])] for i in range(6))
    return "101" + left + "01010" + "".join(R[int(c)] for c in text[7:]) + "101"


def render(text: str, ppm: float = 2, angle: float = 0, *, size: tuple[int,int] = (1280,720),
           center: tuple[float,float] = (490,310), sigma: float = 0, validate: bool = True) -> tuple[Image.Image, list[float]]:
    bits = encode(text, validate=validate)
    scale = 16
    from PIL import ImageDraw
    patch = Image.new("L", (int(round(113 * ppm * scale)), int(round(48 * ppm * scale))), 255)
    draw = ImageDraw.Draw(patch)
    for i, bit in enumerate(bits):
        if bit == "1":
            draw.rectangle((round((11+i)*ppm*scale), round(4*ppm*scale), round((12+i)*ppm*scale)-1, round(44*ppm*scale)-1), fill=0)
    patch = patch.resize((round(113*ppm), round(48*ppm)), Image.Resampling.BOX)
    if sigma:
        patch = patch.filter(ImageFilter.GaussianBlur(sigma))
    patch = patch.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    canvas = Image.new("L", size, 255)
    left = round(center[0] - patch.width/2)
    top = round(center[1] - patch.height/2)
    canvas.paste(patch, (left, top))
    import math
    rad = math.radians(angle)
    cx = left + patch.width/2
    cy = top + patch.height/2
    corners = []
    # Area reduction rounds the patch size; transform the actual raster geometry.
    xppm = round(113 * ppm) / 113.0
    yppm = round(48 * ppm) / 48.0
    for x,y in ((-45.5*xppm,-20*yppm),(49.5*xppm,-20*yppm),(49.5*xppm,20*yppm),(-45.5*xppm,20*yppm)):
        corners.extend((cx+x*math.cos(rad)+y*math.sin(rad),cy-x*math.sin(rad)+y*math.cos(rad)))
    return canvas, corners


def curved_module_position(module: float, *, bow: float = 0,
                           left_skew: float = 0, right_skew: float = 0,
                           left_guard_end: float = 3 / 95,
                           right_guard_start: float = 92 / 95) -> float:
    """Image position in nominal modules, independent of Barry's geometry.

    The outer edges stay at 0 and 95. Each outer guard is linear with an
    independently specified width; the center guard spans 45+bow to 50+bow.
    Only the 42-module digit bands have projective spacing. There are no
    per-digit boundary displacements. Quiet zones continue guard slopes.
    Guard positions are fractions of the full image span, not module units.
    """
    left_anchor = 95 * left_guard_end
    right_anchor = 95 * right_guard_start
    if module <= 3:
        return module * left_anchor / 3
    if module >= 92:
        return right_anchor + (module - 92) * (95 - right_anchor) / 3
    if module <= 45:
        distance = module - 3
        return left_anchor + (45 + bow - left_anchor) * distance / (42 * (1 - left_skew) + left_skew * distance)
    if module < 50:
        return module + bow
    distance = module - 50
    return 50 + bow + (right_anchor - 50 - bow) * distance / (42 * (1 - right_skew) + right_skew * distance)


def render_curved(text: str, ppm: float = 3, angle: float = 0, *,
                  bow: float = 0, left_skew: float = 0, right_skew: float = 0,
                  left_guard_end: float = 3 / 95, right_guard_start: float = 92 / 95,
                  size: tuple[int, int] = (1280, 720),
                  center: tuple[float, float] = (490, 310), sigma: float = 0,
                  validate: bool = True) -> tuple[Image.Image, list[float]]:
    """Rasterize independently warped EAN edges, area-reduce, then rotate.

    ``bow`` moves both central guard anchors in nominal module units;
    independent side skews bow only the digit bands between linear guards.
    Returned corners enclose only the bar body, not quiet zones or digits.
    """
    import math
    from PIL import ImageDraw

    bits = encode(text, validate=validate)
    edges = [curved_module_position(i, bow=bow, left_skew=left_skew,
                                    right_skew=right_skew, left_guard_end=left_guard_end,
                                    right_guard_start=right_guard_start) for i in range(96)]
    if any(not math.isfinite(x) for x in edges) or any(a >= b for a, b in zip(edges, edges[1:])):
        raise ValueError("curved module edges must be finite and increasing")
    scale = 16
    patch_width, patch_height = round(113 * ppm), round(48 * ppm)
    xppm, yppm = patch_width / 113, patch_height / 48
    patch = Image.new("L", (patch_width * scale, patch_height * scale), 255)
    draw = ImageDraw.Draw(patch)
    for i, bit in enumerate(bits):
        if bit == "1":
            left_edge = round((11 + edges[i]) * xppm * scale)
            right_edge = round((11 + edges[i + 1]) * xppm * scale)
            draw.rectangle((left_edge, round(4 * yppm * scale),
                            right_edge - 1, round(44 * yppm * scale) - 1), fill=0)
    patch = patch.resize((patch_width, patch_height), Image.Resampling.BOX)
    if sigma:
        patch = patch.filter(ImageFilter.GaussianBlur(sigma))
    patch = patch.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    canvas = Image.new("L", size, 255)
    left = round(center[0] - patch.width / 2)
    top = round(center[1] - patch.height / 2)
    canvas.paste(patch, (left, top))
    cx, cy = left + patch.width / 2, top + patch.height / 2
    rad = math.radians(angle)
    corners = []
    for x, y in ((-45.5 * xppm, -20 * yppm), (49.5 * xppm, -20 * yppm),
                 (49.5 * xppm, 20 * yppm), (-45.5 * xppm, 20 * yppm)):
        corners.extend((cx + x * math.cos(rad) + y * math.sin(rad),
                        cy - x * math.sin(rad) + y * math.cos(rad)))
    return canvas, corners


def multiple(*, repeated: bool = False, close: bool = False) -> tuple[Image.Image, list[tuple[str,list[float]]]]:
    from PIL import ImageChops
    canvas = Image.new("L", (1280,720), 255)
    rows = [("4006381333931",0,(260,170)), ("0036000291452",37,(930,225)), ("5901234123457",113,(620,535))]
    if repeated:
        rows = [("4006381333931",0,(270,200)), ("4006381333931",37,(920,500))]
    if close:
        rows = [("4006381333931",0,(370,330)), ("5901234123457",0,(620,330))]
    truth = []
    for text,angle,center in rows:
        image,corners = render(text,2,angle,center=center)
        canvas = ImageChops.darker(canvas,image)
        truth.append((text,corners))
    return canvas,truth


def negatives() -> dict[str,Image.Image]:
    import random
    from PIL import ImageDraw
    scenes = {"blank":Image.new("L",(1280,720),255),"gray":Image.new("L",(1280,720),128)}
    rng=random.Random(728314)
    scenes["noise"]=Image.frombytes("L",(1280,720),rng.randbytes(1280*720))
    stripes=Image.new("L",(1280,720),255)
    draw=ImageDraw.Draw(stripes)
    for x in range(300,700,4):draw.rectangle((x,250,x+1,450),fill=0)
    scenes["repeated-stripes"]=stripes
    text=Image.new("L",(1280,720),255)
    ImageDraw.Draw(text).text((300,300),"4006381333931 EAN13 testing without bars",fill=0,font_size=36)
    scenes["text-only"]=text
    scenes["invalid-checksum"]=render("4006381333932",2,17,validate=False)[0]
    broken=render("4006381333931",2,0)[0]
    # Bar-body left edge: center - patch_width/2 + eleven quiet modules.
    left=490-round(113*2)/2+22
    ImageDraw.Draw(broken).rectangle((int(left),270,int(left+6),350),fill=255)
    scenes["broken-guard"]=broken
    scenes["extreme-blur"]=render("4006381333931",2,17,sigma=12)[0]
    impossible=render("0036000291452",2,0)[0]
    # Replace the six left digits by all G: not any EAN first-digit parity.
    d=ImageDraw.Draw(impossible)
    x0=round(490-113*2/2+11*2+3*2)
    d.rectangle((x0,270,x0+84-1,349),fill=255)
    for i,c in enumerate("036000"):
        for j,bit in enumerate(G[int(c)]):
            if bit=="1":d.rectangle((x0+2*(i*7+j),270,x0+2*(i*7+j)+1,349),fill=0)
    scenes["impossible-parity"]=impossible
    return scenes


def difficult(text: str, angle: float, *, illumination: bool = False) -> tuple[Image.Image,list[float]]:
    image,corners=render(text,2,angle,sigma=0 if illumination else .8)
    if illumination:
        data=bytearray(image.tobytes())
        for y in range(image.height):
            for x in range(image.width):
                index=y*image.width+x
                data[index]=max(0,min(255,round(80+100*data[index]/255+30*(x/image.width-.5))))
        image=Image.frombytes("L",image.size,bytes(data))
    return image,corners


def quadratic_illumination(image: Image.Image, corners: list[float], *,
                           baseline: float = 203, trend: float = 0,
                           quadratic: float = -256, contrast: float = 125) -> Image.Image:
    """Apply a quadratic white level and spatially constant black contrast.

    The source raster supplies only independent black occupancy. Illumination
    follows distance along its bar-body axis, not the image's horizontal axis.
    Far outside the barcode, continue the nearest value at t=+/-0.65; the
    entire envelope and the decoder's quiet support retain the polynomial.
    Reject impossible levels instead of clipping them into a different model.
    """
    import math

    if image.mode != "L" or len(corners) != 8:
        raise ValueError("grayscale image and four bar-body corners required")
    dx, dy = corners[2] - corners[0], corners[3] - corners[1]
    length_squared = dx * dx + dy * dy
    if not math.isfinite(length_squared) or length_squared <= 0:
        raise ValueError("nonempty bar-body axis required")
    if not all(math.isfinite(v) for v in (baseline, trend, quadratic, contrast)) or contrast <= 0:
        raise ValueError("finite illumination and positive contrast required")
    extrema = [-0.65, 0.65]
    if quadratic:
        vertex = -trend / (2 * quadratic)
        if -0.65 < vertex < 0.65:
            extrema.append(vertex)
    whites = [baseline + trend * t + quadratic * t * t for t in extrema]
    envelope = [-0.5, 0.5]
    if quadratic and -0.5 < -trend / (2 * quadratic) < 0.5:
        envelope.append(-trend / (2 * quadratic))
    blacks = [baseline + trend * t + quadratic * t * t - contrast for t in envelope]
    if min(whites) < 0 or max(whites) > 255 or min(blacks) < 0:
        raise ValueError("illumination must keep black and white within 0..255")
    source = image.tobytes()
    result = bytearray(len(source))
    for y in range(image.height):
        for x in range(image.width):
            t = ((x + 0.5 - corners[0]) * dx + (y + 0.5 - corners[1]) * dy) / length_squared - 0.5
            t = max(-0.65, min(0.65, t))
            white = baseline + trend * t + quadratic * t * t
            index = y * image.width + x
            value = white - contrast * (1 - source[index] / 255)
            if not 0 <= value <= 255:
                raise ValueError("illuminated pixel outside 0..255")
            result[index] = round(value)
    return Image.frombytes("L", image.size, bytes(result))


def render_quadratic(text: str, ppm: float = 3, angle: float = 0, *,
                     baseline: float = 203, trend: float = 0,
                     quadratic: float = -256, contrast: float = 125,
                     bow: float = 0, left_skew: float = 0, right_skew: float = 0,
                     left_guard_end: float = 3 / 95, right_guard_start: float = 92 / 95,
                     size: tuple[int, int] = (1280, 720),
                     center: tuple[float, float] = (490, 310), sigma: float = 0,
                     validate: bool = True) -> tuple[Image.Image, list[float]]:
    """Independent curved raster with quadratic baseline, never contrast drift."""
    image, corners = render_curved(text, ppm, angle, bow=bow, left_skew=left_skew,
                                  right_skew=right_skew, left_guard_end=left_guard_end,
                                  right_guard_start=right_guard_start, size=size,
                                  center=center, sigma=sigma, validate=validate)
    return quadratic_illumination(image, corners, baseline=baseline, trend=trend,
                                  quadratic=quadratic, contrast=contrast), corners


def quadratic_profile(text: str, *, ppm: float = 3, start: float = 33,
                      count: int = 345, baseline: float = 203, trend: float = 0,
                      quadratic: float = -256, contrast: float = 125,
                      bow: float = 0, left_skew: float = 0, right_skew: float = 0,
                      left_guard_end: float = 3 / 95, right_guard_start: float = 92 / 95,
                      validate: bool = True) -> tuple[list[float], list[float], list[int], float, float]:
    """Exact native-aperture observations from independent EAN interval edges.

    Values remain floating luminances so coefficient recovery can be tested
    without raster rounding. This does not call or use Barry's renderer.
    """
    import math

    bits = encode(text, validate=validate)
    if ppm <= 0 or count <= 0 or contrast <= 0:
        raise ValueError("positive profile dimensions and contrast required")
    end = start + 95 * ppm
    edges = [start + ppm * curved_module_position(i, bow=bow, left_skew=left_skew,
                                                right_skew=right_skew, left_guard_end=left_guard_end,
                                                right_guard_start=right_guard_start) for i in range(96)]
    if any(not math.isfinite(x) for x in edges) or any(a >= b for a, b in zip(edges, edges[1:])):
        raise ValueError("curved module edges must be finite and increasing")
    positions = [i + 0.5 for i in range(count)]
    low_t = min(-0.5, (positions[0] - start) / (end - start) - 0.5)
    high_t = max(0.5, (positions[-1] - start) / (end - start) - 0.5)
    extrema = [low_t, high_t]
    if quadratic:
        vertex = -trend / (2 * quadratic)
        if low_t < vertex < high_t:
            extrema.append(vertex)
    whites = [baseline + trend * t + quadratic * t * t for t in extrema]
    envelope = [-0.5, 0.5]
    if quadratic and -0.5 < -trend / (2 * quadratic) < 0.5:
        envelope.append(-trend / (2 * quadratic))
    blacks = [baseline + trend * t + quadratic * t * t - contrast for t in envelope]
    if not all(math.isfinite(v) for v in whites) or min(whites) < 0 or max(whites) > 255 or min(blacks) < 0:
        raise ValueError("illumination must keep black and white within 0..255")
    values = []
    for x in positions:
        occupied = sum(max(0.0, min(x + 0.5, edges[i + 1]) - max(x - 0.5, edges[i]))
                       for i, bit in enumerate(bits) if bit == "1")
        t = (x - start) / (end - start) - 0.5
        value = baseline + trend * t + quadratic * t * t - contrast * occupied
        if not 0 <= value <= 255:
            raise ValueError("illuminated sample outside 0..255")
        values.append(value)
    return values, positions, [1] * count, start, end


def localization_scenes() -> dict[str, dict]:
    """Independent full stripe-body truth; payload validity is irrelevant.

    Coordinates are in the returned L image, before any detector processing.
    Bar axes are radians in image coordinates (x right, y down), modulo pi.
    Degradation retains the original body, rather than thresholding the image
    to invent new truth. Perspective has no single parallel bar axis.
    """
    import math
    import random
    from PIL import ImageChops

    scenes = {}

    def add(name, image, polygons=(), category="clean", axes=None):
        objects = []
        for index, corners in enumerate(polygons):
            if axes is None:
                # The renderer's second edge follows the bars.
                axis = math.atan2(corners[5] - corners[3],
                                  corners[4] - corners[2]) % math.pi
            else:
                axis = axes[index]
            objects.append({"corners": list(corners), "bar_axis": axis})
        scenes[name] = {"image": image, "objects": objects,
                        "category": category, "coverage": "complete"}

    payload = "4006381333931"
    for angle in (0, 17, 103):
        image, corners = render(payload, 2, angle)
        add(f"clean-{angle}", image, [corners])
    for name, renderer in (
        ("curved", lambda: render_curved(payload, bow=3, left_skew=.2, right_skew=-.2)),
        ("quadratic", lambda: render_quadratic(payload, angle=17)),
        ("blur", lambda: difficult(payload, 17)),
        ("illumination", lambda: difficult(payload, 103, illumination=True)),
    ):
        image, corners = renderer()
        add(name, image, [corners], "degraded")

    # Reuse the exact decode-negative rasters, but never their negative labels.
    negative_images = negatives()
    positive_parameters = {
        "invalid-checksum": ("4006381333932", 17),
        "impossible-parity": ("0036000291452", 0),
        "broken-guard": (payload, 0),
        "extreme-blur": (payload, 17),
    }
    for name, image in negative_images.items():
        if name in positive_parameters:
            text, angle = positive_parameters[name]
            _, corners = render(text, 2, angle, validate=False)
            add(name, image, [corners], "degraded")
        else:
            category = "structured-distractor" if name == "repeated-stripes" else "background"
            add(name, image, category=category)

    for name, options in (("multiple", {}), ("repeated", {"repeated": True}),
                          ("close", {"close": True})):
        image, rows = multiple(**options)
        add(name, image, [corners for _, corners in rows], "multiple")

    image, corners = render(payload, 2, 0)
    short = image.resize((image.width, image.height // 4), Image.Resampling.BOX)
    short_corners = [value if i % 2 == 0 else value / 4
                     for i, value in enumerate(corners)]
    add("short-height", short, [short_corners], "short-height")

    # Average translations without wrapping pixels across frame boundaries.
    motion = None
    for index, dx in enumerate(range(-6, 7)):
        shifted = Image.new("L", image.size, 255)
        shifted.paste(image, (dx, 0))
        motion = shifted if motion is None else Image.blend(motion, shifted, 1 / (index + 1))
    add("motion-blur", motion, [corners], "degraded")

    # Explicit invertible homography: (x,y) -> (x,y)/(1+k*x).
    # Pillow takes the inverse map from destination to source.
    k = .0004
    perspective = image.transform(image.size, Image.Transform.PERSPECTIVE,
                                  (1, 0, 0, 0, 1, 0, -k, 0),
                                  Image.Resampling.BICUBIC, fillcolor=255)
    warped = []
    for x, y in zip(corners[::2], corners[1::2]):
        warped.extend((x / (1 + k * x), y / (1 + k * x)))
    add("perspective", perspective, [warped], "perspective", axes=[None])

    rng = random.Random(728314)
    texture = Image.frombytes("L", image.size,
                              bytes(rng.randrange(175, 256) for _ in range(image.width * image.height)))
    add("textured-background", ImageChops.darker(texture, image), [corners], "textured")
    image, corners = render(payload, 1.5, 17, size=(2560, 1600), center=(1900, 1200))
    add("small-in-large", image, [corners], "small-in-large")
    # Body remains wholly in-frame, with less than one module at the left edge.
    image, corners = render(payload, 2, 0, size=(333, 211), center=(92, 65))
    add("near-edge", image, [corners], "near-edge")
    return scenes


def decoded_overlap_cases():
    """Independent fitted-area/evidence fixtures, not recognition hints."""
    def rect(left, top, right, bottom):
        return (left, top, right, top, right, bottom, left, bottom)

    def record(corners, error=.02, text="4006381333931", symbology="EAN_13",
               votes=3, scanlines=4):
        return dict(corners=tuple(float(v) for v in corners), fit_error=error,
                    text=text, symbology=symbology, votes=votes, scanlines=scanlines)

    body = rect(40, 60, 240, 100)
    nested = rect(40, 40, 240, 120)
    left = rect(40, 60, 140, 100)
    right = rect(140, 60, 240, 100)
    bridge = rect(90, 60, 190, 100)
    return (
        ("contained-size-mismatch", (record(body), record(nested, .01)), (1,)),
        ("inclusive-half", (record(body), record(rect(140, 60, 340, 100), .01)), (1,)),
        ("below-half", (record(body), record(rect(140.0001, 60, 340.0001, 100), .01)), (0, 1)),
        ("different-orientation", (record(body), record(rect(120, 40, 160, 120), .01)), (1,)),
        ("different-reading", (record(body), record(nested, .01, "96385074", "EAN_8")), (1,)),
        ("same-value-separate", (record(body), record(rect(340, 60, 540, 100), .01)), (0, 1)),
        ("polygon-not-bounds", (
            record((40, 40, 240, 240, 232, 248, 32, 48)),
            record((60, 40, 260, 240, 252, 248, 52, 48), .01)), (0, 1)),
        ("bridge-replaces-all", (record(left, .03), record(right, .02),
                                 record(bridge, .01)), (2,)),
        ("bridge-blocked-no-mutation", (record(left, .03), record(right, .02),
                                        record(bridge, .025)), (0, 1)),
        ("existing-wins-tie", (record(body), record(body, votes=7, scanlines=7)), (0,)),
    )
