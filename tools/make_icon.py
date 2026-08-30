"""Generate a simple .ico for the editor: orange rift-diamond on dark ground."""
import struct

SIZE = 32
BG = (45, 45, 48, 255)
EDGE = (200, 120, 40, 255)
INNER = (120, 60, 20, 255)
CORE = (250, 200, 120, 255)

pixels = []
c = (SIZE - 1) / 2
for y in range(SIZE):
    row = []
    for x in range(SIZE):
        d = abs(x - c) + abs(y - c)  # diamond distance
        if d <= 4:
            col = CORE
        elif d <= 11:
            col = INNER
        elif d <= 14:
            col = EDGE
        elif x in (0, SIZE - 1) or y in (0, SIZE - 1):
            col = EDGE
        else:
            col = BG
        row.append(col)
    pixels.append(row)

# BMP data: header + bottom-up BGRA + AND mask
bmp = struct.pack("<IiiHHIIiiII", 40, SIZE, SIZE * 2, 1, 32, 0, 0, 0, 0, 0, 0)
body = bytearray()
for y in range(SIZE - 1, -1, -1):
    for (r, g, b, a) in pixels[y]:
        body += bytes((b, g, r, a))
mask = bytes(4 * SIZE)  # all opaque
data = bmp + bytes(body) + mask

ico = struct.pack("<HHH", 0, 1, 1)
ico += struct.pack("<BBBBHHII", SIZE, SIZE, 0, 0, 1, 32, len(data), 22)
ico += data

out = r"D:\SteamLibrary\steamapps\common\Grim Dawn\gd-save-editor\icon.ico"
with open(out, "wb") as f:
    f.write(ico)
print("wrote", out, len(ico), "bytes")
