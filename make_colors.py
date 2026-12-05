#!/usr/bin/env python3
"""Считает для каждого стикера цвет панели и пишет stickers/colors.json.
Цвет панели — того же оттенка, что и стикер, но заметно светлее или темнее, чтобы не сливаться с ним.
Чтобы поменять цвет вручную, откройте colors.json и замените значение; при следующем запуске
вручную заданные цвета (ключи, начинающиеся без '_auto') не перезаписываются, если запустить с --keep.
Использование:  python make_colors.py [папка_stickers] [--keep]"""
import colorsys, json, os, sys
from PIL import Image

EXT = (".png", ".webp", ".jpg", ".jpeg")


def load_pixels(path):
    im = Image.open(path).convert("RGBA")
    im.thumbnail((120, 120))
    d = im.tobytes()
    return [(d[i], d[i + 1], d[i + 2]) for i in range(0, len(d), 4) if d[i + 3] > 200]


def dominant(pixels):
    """Главный цвет стикера: самый частый яркий оттенок (серые/белые/чёрные почти не считаем)."""
    bins = {}
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.18 or v < 0.15:
            continue
        k = int(h * 24) % 24
        bins.setdefault(k, []).append((r, g, b, s * v))
    if not bins:   # стикер почти серый — берём средний цвет
        n = len(pixels) or 1
        return tuple(sum(p[i] for p in pixels) / n for i in range(3))
    best = max(bins.values(), key=lambda v: sum(x[3] for x in v))
    n = len(best)
    return tuple(sum(p[i] for p in best) / n for i in range(3))


def similarity(pixels, color, thr=48):
    """Доля пикселей стикера, близких по цвету к панели (чем меньше, тем лучше)."""
    cr, cg, cb = color
    close = sum(1 for r, g, b in pixels
                if (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2 < thr * thr)
    return close / max(1, len(pixels))


def panel_color(pixels):
    r, g, b = dominant(pixels)
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    ps = min(0.65, max(0.28, s * 0.75))
    best = None
    for dl in (0.30, -0.30, 0.38, -0.38, 0.24, -0.24, 0.45, -0.45):
        pl = l + dl
        if not 0.18 <= pl <= 0.90:
            continue
        pr, pg, pb = (int(round(c * 255)) for c in colorsys.hls_to_rgb(h, pl, ps))
        score = similarity(pixels, (pr, pg, pb))
        # предпочитаем первые варианты (ближе к цвету стикера), если они не сливаются
        if score < 0.12:
            return "#%02X%02X%02X" % (pr, pg, pb), score
        if best is None or score < best[1]:
            best = ("#%02X%02X%02X" % (pr, pg, pb), score)
    return best


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    folder = args[0] if args else "stickers"
    keep = "--keep" in sys.argv
    out_path = os.path.join(folder, "colors.json")
    old = json.load(open(out_path, encoding="utf-8")) if keep and os.path.exists(out_path) else {}
    result = dict(old)
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(EXT) or (keep and name in old):
            continue
        color, score = panel_color(load_pixels(os.path.join(folder, name)))
        result[name] = color
        print(f"{name}: {color}  (схожесть со стикером {score:.0%})")
    json.dump(result, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    print("Записано:", out_path)
