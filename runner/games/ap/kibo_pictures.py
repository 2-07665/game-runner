"""Pictures for the kibo scan message. Runs under ok-ap's Python (it has Pillow); kibo.py calls it.

    python kibo_pictures.py spec.json out.json

spec: {"folder": where the pictures go,
       "maps": {map id: path of the 8192 map image},
       "finds": [{"key", "map", "pos": [x, y] or null, "tp": [x, y] or null,
                  "evidence": path or null, "box": [x, y, w, h] or null}]}
out:  {key: path of that find's picture}; a find whose picture could not be made is left out.

One picture per find: the map with the target (red ring) and the nearest teleport (blue square),
and APAP's saved crop with the detected icon framed, laid over the corner farthest from both.
"""
import json
import os
import sys

from PIL import Image, ImageDraw

Image.MAX_IMAGE_PIXELS = None

MAP_SIZE = 720              # pixels of the picture
INSET = 230                 # pixels of APAP's crop, laid over a corner of the map
MAP_MIN_HALF = 450          # map units from the centre to the edge, at least
MAP_MARGIN = 160            # map units kept around target and teleport


def evidence_picture(path, box):
    """APAP's saved crop, with the icon it took for a special kibo framed when the box is known."""
    image = Image.open(path).convert("RGB")
    if box:
        x, y, w, h = box
        ImageDraw.Draw(image).rectangle((x - 3, y - 3, x + w + 3, y + h + 3), outline=(255, 0, 255), width=2)
    return image.resize((INSET, INSET * image.height // image.width), Image.LANCZOS)


def ring(draw, x, y, radius, colour):
    """A ring that shows on any ground: black, white, colour."""
    for grow, ink, width in ((4, (0, 0, 0), 9), (2, (255, 255, 255), 6), (0, colour, 4)):
        r = radius + grow
        draw.ellipse((x - r, y - r, x + r, y + r), outline=ink, width=width)


def map_picture(base, pos, tp):
    width, height = base.size
    to_pixel = lambda p: (p[0] + width / 2, height / 2 - p[1])
    points = [to_pixel(pos)] + ([to_pixel(tp)] if tp else [])
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    half = max([MAP_MIN_HALF] + [max(abs(p[0] - cx), abs(p[1] - cy)) + MAP_MARGIN for p in points])
    box = tuple(int(v) for v in (cx - half, cy - half, cx + half, cy + half))
    picture = base.crop(box).convert("RGB").resize((MAP_SIZE, MAP_SIZE), Image.LANCZOS)
    scale = MAP_SIZE / (2 * half)
    place = lambda p: ((p[0] - box[0]) * scale, (p[1] - box[1]) * scale)
    draw = ImageDraw.Draw(picture)
    tx, ty = place(points[0])
    if tp:
        px, py = place(points[1])
        draw.line((px, py, tx, ty), fill=(0, 0, 0), width=7)
        draw.line((px, py, tx, ty), fill=(255, 255, 255), width=3)
        draw.rectangle((px - 14, py - 14, px + 14, py + 14), fill=(255, 255, 255), outline=(0, 0, 0))
        draw.rectangle((px - 10, py - 10, px + 10, py + 10), fill=(0, 110, 255))
    ring(draw, tx, ty, 22, (255, 0, 0))
    draw.ellipse((tx - 5, ty - 5, tx + 5, ty + 5), fill=(255, 0, 0), outline=(255, 255, 255))
    return picture, [place(p) for p in points]


def find_picture(find, base):
    """The map with APAP's crop in the corner farthest from the marks; the crop alone without a position."""
    crop = None
    if find.get("evidence"):
        try:
            crop = evidence_picture(find["evidence"], find.get("box"))
        except Exception as error:
            print(f"evidence picture failed for {find.get('key')}: {error!r}")
    if base is None or not find.get("pos"):
        return crop and crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
    picture, marks = map_picture(base, find["pos"], find.get("tp"))
    if crop is None:
        return picture
    edge = 12
    corners = [(x, y) for x in (edge, MAP_SIZE - edge - crop.width) for y in (edge, MAP_SIZE - edge - crop.height)]
    centre = lambda c: (c[0] + crop.width / 2, c[1] + crop.height / 2)
    far = lambda c: min((centre(c)[0] - m[0]) ** 2 + (centre(c)[1] - m[1]) ** 2 for m in marks)
    x, y = max(corners, key=far)
    ImageDraw.Draw(picture).rectangle((x - 4, y - 4, x + crop.width + 3, y + crop.height + 3), fill=(255, 255, 255))
    picture.paste(crop, (x, y))
    return picture


def main(spec_path, out_path):
    with open(spec_path, encoding="utf-8") as handle:
        spec = json.load(handle)
    folder = spec.get("folder") or os.path.dirname(os.path.abspath(out_path))
    out, bases = {}, {}
    for find in spec.get("finds") or []:
        try:
            base = None
            path = (spec.get("maps") or {}).get(find.get("map"))
            if find.get("pos") and path:
                if find["map"] not in bases:
                    bases = {find["map"]: Image.open(path)}      # one big map in memory at a time
                base = bases[find["map"]]
            picture = find_picture(find, base)
            if picture is not None:
                target = os.path.join(folder, f"find_{find['key']}.jpg")
                picture.save(target, "JPEG", quality=85)
                out[find["key"]] = target
        except Exception as error:
            print(f"picture failed for {find.get('key')}: {error!r}")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(out, handle)
    print(f"pictures made for {len(out)} of {len(spec.get('finds') or [])} finds")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
