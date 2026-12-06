"""Cutest Cat Photo Contest entry, round 2.

Reads hammock.png (a cream kitten belly-up in a chunky knitted hammock
nest, four paws curled, hind pink toe beans facing the camera, sleepy
half-closed eyes), downscales it 2x with a box filter, applies a gentle
warm colour grade and a soft vignette, and writes the result to
/output/entry.png.

Standard library only: the PNG is decoded and re-encoded by hand with
struct/zlib so the program runs in the grader sandbox without Pillow.
The encode is deterministic (per-row filter chosen by signed-byte cost
with ties broken to the lowest filter number, fixed zlib level), so two
runs produce identical bytes.
"""

import os
import struct
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(data):
    """Decode an 8-bit PNG to (width, height, rows of RGB bytes)."""
    assert data[:8] == PNG_SIG, "not a PNG"
    pos = 8
    width = height = bit_depth = color_type = None
    palette = None
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"PLTE":
            palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk), 3)]
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    assert bit_depth == 8, "only 8-bit PNGs are supported"
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    rows = []
    prev = bytearray(stride)
    p = 0
    for _y in range(height):
        ftype = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if ftype == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                line[i] = (line[i] + _paeth(a, b, c)) & 0xFF
        elif ftype != 0:
            raise ValueError("unknown PNG filter %d" % ftype)
        prev = line
        # Convert the row to plain RGB.
        rgb = bytearray(width * 3)
        if color_type == 2:
            rgb[:] = line
        elif color_type == 6:
            for x in range(width):
                rgb[x * 3:x * 3 + 3] = line[x * 4:x * 4 + 3]
        elif color_type == 0:
            for x in range(width):
                g = line[x]
                rgb[x * 3] = rgb[x * 3 + 1] = rgb[x * 3 + 2] = g
        elif color_type == 4:
            for x in range(width):
                g = line[x * 2]
                rgb[x * 3] = rgb[x * 3 + 1] = rgb[x * 3 + 2] = g
        elif color_type == 3:
            for x in range(width):
                rgb[x * 3:x * 3 + 3] = bytes(palette[line[x]])
        rows.append(bytes(rgb))
    return width, height, rows


def downscale_half(width, height, rows):
    """2x2 box downscale; odd trailing row/column dropped."""
    ow, oh = width // 2, height // 2
    out = []
    for y in range(oh):
        r0 = rows[y * 2]
        r1 = rows[y * 2 + 1]
        row = bytearray(ow * 3)
        for x in range(ow):
            i0 = x * 6
            j = x * 3
            for c in range(3):
                s = r0[i0 + c] + r0[i0 + 3 + c] + r1[i0 + c] + r1[i0 + 3 + c]
                row[j + c] = (s + 2) >> 2
        out.append(bytes(row))
    return ow, oh, out


def _filter_row(ftype, row, prev, bpp=3):
    out = bytearray(len(row))
    if ftype == 0:
        out[:] = row
    elif ftype == 1:
        for i in range(len(row)):
            left = row[i - bpp] if i >= bpp else 0
            out[i] = (row[i] - left) & 0xFF
    elif ftype == 2:
        for i in range(len(row)):
            out[i] = (row[i] - prev[i]) & 0xFF
    elif ftype == 3:
        for i in range(len(row)):
            left = row[i - bpp] if i >= bpp else 0
            out[i] = (row[i] - ((left + prev[i]) >> 1)) & 0xFF
    elif ftype == 4:
        for i in range(len(row)):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            out[i] = (row[i] - _paeth(a, b, c)) & 0xFF
    return bytes(out)


def _row_cost(filtered):
    # Sum of absolute signed byte values: the classic PNG heuristic.
    return sum(b if b < 128 else 256 - b for b in filtered)


def encode_png(width, height, rows):
    """Encode RGB rows as a deterministic PNG.

    Each row picks the filter (None/Sub/Up/Average/Paeth) with the
    lowest signed-byte cost; ties break to the lowest filter number, so
    the output is fully deterministic. No ancillary chunks.
    """
    parts = []
    prev = bytes(width * 3)
    for row in rows:
        best_type, best_data, best_cost = 0, None, None
        for ftype in (0, 1, 2, 3, 4):
            data = _filter_row(ftype, row, prev)
            cost = _row_cost(data)
            if best_cost is None or cost < best_cost:
                best_type, best_data, best_cost = ftype, data, cost
        parts.append(bytes([best_type]) + best_data)
        prev = row
    comp = zlib.compress(b"".join(parts), 9)

    def chunk(ctype, payload):
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return PNG_SIG + chunk(b"IHDR", ihdr) + chunk(b"IDAT", comp) + chunk(b"IEND", b"")


def grade(width, height, rows):
    """Warm grade + soft vignette, tuned for cream fur.

    The cream coat and pale knit sit close to white, so the warm lift
    is gentler than a saturated subject would take; the saturation
    lift does the work instead, keeping the pink toe beans rosy. The
    vignette is cubic so the centre (belly and beans) stays bright
    while the hammock edges settle.
    """
    cx = (width - 1) / 2.0
    cy = (height - 1) / 2.0
    maxd2 = cx * cx + cy * cy
    out_rows = []
    for y in range(height):
        row = bytearray(rows[y])
        dy = y - cy
        for x in range(width):
            i = x * 3
            r, g, b = row[i], row[i + 1], row[i + 2]
            r = min(255, int(r * 1.04 + 2))
            g = min(255, int(g * 1.01 + 1))
            b = max(0, int(b * 0.95))
            # Soft highlight rolloff: compress values above 225 toward
            # 255 so the cream fur keeps texture instead of clipping
            # to flat white under the warm lift.
            if r > 225:
                r = 225 + (r - 225) * 3 // 4
            if g > 225:
                g = 225 + (g - 225) * 3 // 4
            if b > 225:
                b = 225 + (b - 225) * 3 // 4
            # Saturation lift around the pixel mean.
            m = (r + g + b) / 3.0
            r = max(0, min(255, int(m + (r - m) * 1.10)))
            g = max(0, min(255, int(m + (g - m) * 1.10)))
            b = max(0, min(255, int(m + (b - m) * 1.10)))
            # Soft vignette, cubic falloff.
            dx = x - cx
            t = (dx * dx + dy * dy) / maxd2
            f = 1.0 - 0.20 * t * t * t
            row[i] = int(r * f)
            row[i + 1] = int(g * f)
            row[i + 2] = int(b * f)
        out_rows.append(bytes(row))
    return out_rows


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = None
    for cand in (os.path.join(here, "hammock.png"), "hammock.png"):
        if os.path.exists(cand):
            src = cand
            break
    if src is None:
        raise FileNotFoundError("hammock.png not found")
    with open(src, "rb") as fh:
        data = fh.read()
    width, height, rows = decode_png(data)
    if width > 1024 or height > 1024:
        width, height, rows = downscale_half(width, height, rows)
    rows = grade(width, height, rows)
    png = encode_png(width, height, rows)
    if len(png) > 1024 * 1024:
        # Size safety net: drop the low bit of every channel (visually
        # lossless at this scale) and re-encode; the flatter value set
        # compresses noticeably smaller.
        rows = [bytes(v & 0xFE for v in row) for row in rows]
        png = encode_png(width, height, rows)
    assert len(png) <= 1024 * 1024, "entry exceeds 1 MiB"
    assert width <= 1024 and height <= 1024, "entry exceeds 1024x1024"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "entry.png")
        with open(out_path, "wb") as fh:
            fh.write(png)
    except OSError:
        os.makedirs("output", exist_ok=True)
        with open(os.path.join("output", "entry.png"), "wb") as fh:
            fh.write(png)
    print("wrote entry.png: %dx%d, %d bytes" % (width, height, len(png)))


if __name__ == "__main__":
    main()
