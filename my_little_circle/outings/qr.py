"""A small, dependency-free QR code encoder (byte mode, error correction M).

Ported from Project Nayuki's reference "QR Code generator" (MIT licence,
https://www.nayuki.io/page/qr-code-generator-library) and trimmed to what the
share card needs: UTF-8 byte mode, error-correction level M and versions 1–10
(up to 213 bytes, plenty for an outing URL). Output is an SVG string or PNG
bytes (via Pillow, already a dependency).

Generating the code here, rather than with a third-party API or a CDN script,
means a private outing's link never leaves this server and the code renders
without JavaScript.
"""

from collections import deque
from io import BytesIO
from xml.sax.saxutils import escape

MAX_VERSION = 10

# Error correction level M, indexed by version (index 0 unused).
_ECC_CODEWORDS_PER_BLOCK = (None, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)
_NUM_ERROR_CORRECTION_BLOCKS = (None, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
_ECL_FORMAT_BITS = 0  # Level M

_PENALTY_N1, _PENALTY_N2, _PENALTY_N3, _PENALTY_N4 = 3, 3, 40, 10

_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


class QrDataTooLong(ValueError):
    """The text does not fit in the largest supported QR version."""


def _bit(value, i):
    return (value >> i) & 1 != 0


def _num_raw_data_modules(ver):
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        numalign = ver // 7 + 2
        result -= (25 * numalign - 10) * numalign - 55
        if ver >= 7:
            result -= 36
    return result


def _num_data_codewords(ver):
    return (
        _num_raw_data_modules(ver) // 8
        - _ECC_CODEWORDS_PER_BLOCK[ver] * _NUM_ERROR_CORRECTION_BLOCKS[ver]
    )


def _rs_multiply(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _rs_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _rs_multiply(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _rs_multiply(coef, factor)
    return result


def _add_ecc_and_interleave(data, ver):
    numblocks = _NUM_ERROR_CORRECTION_BLOCKS[ver]
    blockecclen = _ECC_CODEWORDS_PER_BLOCK[ver]
    rawcodewords = _num_raw_data_modules(ver) // 8
    numshortblocks = numblocks - rawcodewords % numblocks
    shortblocklen = rawcodewords // numblocks

    divisor = _rs_divisor(blockecclen)
    blocks = []
    k = 0
    for i in range(numblocks):
        length = shortblocklen - blockecclen + (0 if i < numshortblocks else 1)
        dat = list(data[k : k + length])
        k += length
        ecc = _rs_remainder(dat, divisor)
        if i < numshortblocks:
            dat.append(0)
        blocks.append(dat + ecc)

    result = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            # Skip the padding byte in short blocks.
            if i != shortblocklen - blockecclen or j >= numshortblocks:
                result.append(block[i])
    return result


def _encode_data(payload):
    """Pick the smallest version and return (version, data codewords)."""
    for ver in range(1, MAX_VERSION + 1):
        count_bits = 8 if ver <= 9 else 16
        capacity_bits = _num_data_codewords(ver) * 8
        used_bits = 4 + count_bits + 8 * len(payload)
        if len(payload) < (1 << count_bits) and used_bits <= capacity_bits:
            break
    else:
        raise QrDataTooLong(f"{len(payload)} bytes is too long for a QR code here.")

    bits = []

    def append(value, length):
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    append(0b0100, 4)  # Byte mode
    append(len(payload), count_bits)
    for byte in payload:
        append(byte, 8)
    append(0, min(4, capacity_bits - len(bits)))  # Terminator
    append(0, -len(bits) % 8)  # Byte align
    pad = 0xEC
    while len(bits) < capacity_bits:
        append(pad, 8)
        pad ^= 0xEC ^ 0x11

    codewords = [
        int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8)
    ]
    return ver, codewords


class QrMatrix:
    """A finished QR symbol. ``modules[y][x]`` is True for a dark module."""

    def __init__(self, version, mask, modules):
        self.version = version
        self.mask = mask
        self.modules = modules
        self.size = len(modules)

    def is_dark(self, x, y):
        return 0 <= x < self.size and 0 <= y < self.size and self.modules[y][x]


class _Builder:
    def __init__(self, ver):
        self.ver = ver
        self.size = ver * 4 + 17
        self.modules = [[False] * self.size for _ in range(self.size)]
        self.isfunction = [[False] * self.size for _ in range(self.size)]

    def set_function(self, x, y, dark):
        self.modules[y][x] = dark
        self.isfunction[y][x] = True

    # Function patterns ------------------------------------------------------

    def draw_function_patterns(self):
        size = self.size
        for i in range(size):
            self.set_function(6, i, i % 2 == 0)
            self.set_function(i, 6, i % 2 == 0)
        self.draw_finder(3, 3)
        self.draw_finder(size - 4, 3)
        self.draw_finder(3, size - 4)

        positions = self.alignment_positions()
        n = len(positions)
        for i in range(n):
            for j in range(n):
                if (i, j) not in ((0, 0), (0, n - 1), (n - 1, 0)):
                    self.draw_alignment(positions[i], positions[j])
        self.draw_format_bits(0)  # Placeholder so the area counts as function
        self.draw_version()

    def alignment_positions(self):
        ver = self.ver
        if ver == 1:
            return []
        numalign = ver // 7 + 2
        step = (ver * 8 + numalign * 3 + 5) // (numalign * 4 - 4) * 2
        result = [self.size - 7 - i * step for i in range(numalign - 1)] + [6]
        return list(reversed(result))

    def draw_finder(self, x, y):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                xx, yy = x + dx, y + dy
                if 0 <= xx < self.size and 0 <= yy < self.size:
                    self.set_function(xx, yy, max(abs(dx), abs(dy)) not in (2, 4))

    def draw_alignment(self, x, y):
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                self.set_function(x + dx, y + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format_bits(self, mask):
        data = _ECL_FORMAT_BITS << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412

        for i in range(0, 6):
            self.set_function(8, i, _bit(bits, i))
        self.set_function(8, 7, _bit(bits, 6))
        self.set_function(8, 8, _bit(bits, 7))
        self.set_function(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self.set_function(14 - i, 8, _bit(bits, i))

        size = self.size
        for i in range(0, 8):
            self.set_function(size - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self.set_function(8, size - 15 + i, _bit(bits, i))
        self.set_function(8, size - 8, True)  # The dark module

    def draw_version(self):
        if self.ver < 7:
            return
        rem = self.ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = self.ver << 12 | rem
        for i in range(18):
            dark = _bit(bits, i)
            a = self.size - 11 + i % 3
            b = i // 3
            self.set_function(a, b, dark)
            self.set_function(b, a, dark)

    # Data ------------------------------------------------------------------

    def draw_codewords(self, data):
        size = self.size
        i = 0
        total = len(data) * 8
        for right in range(size - 1, 0, -2):
            if right <= 6:
                right -= 1  # Skip the vertical timing column
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = size - 1 - vert if upward else vert
                    if not self.isfunction[y][x] and i < total:
                        self.modules[y][x] = _bit(data[i >> 3], 7 - (i & 7))
                        i += 1

    def apply_mask(self, mask):
        masker = _MASKS[mask]
        for y in range(self.size):
            row, isfunc = self.modules[y], self.isfunction[y]
            for x in range(self.size):
                if not isfunc[x] and masker(x, y):
                    row[x] = not row[x]

    # Mask choice -----------------------------------------------------------

    def penalty(self):
        size = self.size
        modules = self.modules
        result = 0

        def line_penalty(cells):
            nonlocal result
            runcolor = False
            runlen = 0
            history = deque([0] * 7, 7)
            for cell in cells:
                if cell == runcolor:
                    runlen += 1
                    if runlen == 5:
                        result += _PENALTY_N1
                    elif runlen > 5:
                        result += 1
                else:
                    self._add_history(runlen, history)
                    if not runcolor:
                        result += self._count_finder_like(history) * _PENALTY_N3
                    runcolor = cell
                    runlen = 1
            result += self._terminate_and_count(runcolor, runlen, history) * _PENALTY_N3

        for y in range(size):
            line_penalty(modules[y])
        for x in range(size):
            line_penalty(modules[y][x] for y in range(size))

        for y in range(size - 1):
            for x in range(size - 1):
                color = modules[y][x]
                if color == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                    result += _PENALTY_N2

        dark = sum(cell for row in modules for cell in row)
        total = size * size
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        result += k * _PENALTY_N4
        return result

    def _count_finder_like(self, history):
        n = history[1]
        core = (
            n > 0
            and history[2] == history[4] == history[5] == n
            and history[3] == n * 3
        )
        return (1 if core and history[0] >= n * 4 and history[6] >= n else 0) + (
            1 if core and history[6] >= n * 4 and history[0] >= n else 0
        )

    def _terminate_and_count(self, runcolor, runlen, history):
        if runcolor:
            self._add_history(runlen, history)
            runlen = 0
        runlen += self.size  # Light border after the final run
        self._add_history(runlen, history)
        return self._count_finder_like(history)

    def _add_history(self, runlen, history):
        if history[0] == 0:
            runlen += self.size  # Light border before the first run
        history.appendleft(runlen)


def encode(text, mask=None):
    """Encode ``text`` (UTF-8) as a QR code with error correction level M.

    ``mask`` (0–7) pins the data mask; by default the lowest-penalty mask is
    chosen, as the standard describes. Raises ``QrDataTooLong``.
    """
    if mask is not None and mask not in range(8):
        raise ValueError("mask must be 0–7")
    payload = text.encode("utf-8")
    ver, data = _encode_data(payload)

    builder = _Builder(ver)
    builder.draw_function_patterns()
    builder.draw_codewords(_add_ecc_and_interleave(data, ver))

    if mask is None:
        best_penalty = None
        for candidate in range(8):
            builder.apply_mask(candidate)
            builder.draw_format_bits(candidate)
            penalty = builder.penalty()
            if best_penalty is None or penalty < best_penalty:
                mask, best_penalty = candidate, penalty
            builder.apply_mask(candidate)  # XOR again to undo
    builder.apply_mask(mask)
    builder.draw_format_bits(mask)
    return QrMatrix(ver, mask, builder.modules)


def to_svg(matrix, border=4, title=""):
    """Render as a standalone SVG: one path, crisp edges, white background."""
    dim = matrix.size + border * 2
    parts = []
    for y, row in enumerate(matrix.modules):
        x = 0
        while x < matrix.size:
            if row[x]:
                start = x
                while x < matrix.size and row[x]:
                    x += 1
                parts.append(f"M{start + border} {y + border}h{x - start}v1h-{x - start}z")
            else:
                x += 1
    title_el = f"<title>{escape(title)}</title>" if title else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim * 8}" height="{dim * 8}" shape-rendering="crispEdges" role="img">'
        f"{title_el}"
        f'<rect width="100%" height="100%" fill="#fff"/>'
        f'<path fill="#000" d="{"".join(parts)}"/>'
        "</svg>"
    )


def to_png(matrix, scale=8, border=4):
    """Render as PNG bytes, ``scale`` pixels per module."""
    from PIL import Image

    dim = matrix.size + border * 2
    image = Image.new("1", (dim, dim), 1)
    pixels = image.load()
    for y, row in enumerate(matrix.modules):
        for x, dark in enumerate(row):
            if dark:
                pixels[x + border, y + border] = 0
    image = image.resize((dim * scale, dim * scale), Image.Resampling.NEAREST)
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
