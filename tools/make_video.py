#!/usr/bin/env python3
"""Bir Gün Bir İsim – dikey kısa video üretici.

Kullanım:
    python3 tools/make_video.py spec.json

spec.json örneği:
{
  "slug": "2026-11-29-christian-doppler",
  "voice": "/tmp/voice.mp3",                 # ElevenLabs çıktısı (tüm satırlar tek seste, satır aralarında boş satır)
  "images": ["https://images.unsplash.com/...", "..."],   # Unsplash download_asset URL'leri
  "lines": [                                  # konuşma sırasıyla, her cümle grubu bir satır
    {"caption": "Ambulans geçerken siren\\nneden birden kalınlaşır?", "style": "big", "image": 0},
    {"caption": "CHRISTIAN\\nDOPPLER", "style": "name", "image": 1},
    ...
    {"caption": "BİR GÜN BİR İSİM\\nHer akşam 20:00", "style": "brand", "image": 6}
  ]
}
style: big | mid | name | list | brand
Satır sınırları seste otomatik bulunur: satır sayısı - 1 kadar en uzun sessizlik.
Çıktı: videos/<slug>.mp4 (1080x1920, 30 fps, H.264 + AAC)
"""
import json, os, re, subprocess, sys, tempfile, urllib.request
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H, FPS = 1080, 1920, 30
ACCENT = (226, 96, 62)
FONT_DIRS = ["/usr/share/fonts/truetype/google-fonts/ofl/"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_font(rel):
    for d in FONT_DIRS:
        if os.path.exists(d + rel):
            return d + rel
    local = os.path.join(ROOT, "tools", "fonts", os.path.basename(rel))
    if os.path.exists(local):
        return local
    raise FileNotFoundError(rel)


MONT = find_font("montserrat/Montserrat[wght].ttf")
SERIF = find_font("crimsontext/CrimsonText-Bold.ttf")


def font(path, size, wght=None):
    f = ImageFont.truetype(path, size)
    if wght:
        f.set_variation_by_axes([wght])
    return f


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def silences(path, noise="-32dB", d=0.18):
    err = subprocess.run(["ffmpeg", "-i", path, "-af", f"silencedetect=noise={noise}:d={d}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", err)]
    return list(zip(starts, ends))


def boundaries(voice, n_lines):
    total = duration(voice)
    gaps = [(e - s, s, e) for s, e in silences(voice) if s > 0.3 and e < total - 0.3]
    need = n_lines - 1
    if len(gaps) < need:
        gaps = [(e - s, s, e) for s, e in silences(voice, "-30dB", 0.12) if s > 0.3 and e < total - 0.3]
    if len(gaps) < need:
        raise SystemExit(f"Seste {need} duraklama bulunamadı (bulunan {len(gaps)}). Satırları azalt ya da sesi yeniden üret.")
    chosen = sorted(sorted(gaps, reverse=True)[:need], key=lambda g: g[1])
    cuts = [round((s + e) / 2, 2) for _, s, e in chosen]
    end = round(total + 0.6, 2)
    return [0.0] + cuts + [end], end


def caption_png(path, text, style):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    f = {"name": font(SERIF, 112), "brand": font(SERIF, 96), "big": font(MONT, 70, 800),
         "list": font(MONT, 66, 800)}.get(style, font(MONT, 58, 750))
    lines = text.split("\n")
    d = ImageDraw.Draw(im)
    lh = int(f.size * 1.22)
    total = lh * len(lines)
    y0 = int(H * 0.66) - total // 2
    widths = []
    for ln in lines:
        w = d.textlength(ln, font=f)
        widths.append(w)
    if max(widths) > W - 100:  # çok uzun satır: yazıyı küçült
        scale = (W - 100) / max(widths)
        f = ImageFont.truetype(f.path, int(f.size * scale))
        if f.path == MONT:
            f.set_variation_by_axes([780])
        lh = int(f.size * 1.22); total = lh * len(lines); y0 = int(H * 0.66) - total // 2
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    for k, ln in enumerate(lines):
        if style == "brand" and k == 1:
            continue
        tw = d.textlength(ln, font=f)
        sd.text(((W - tw) / 2 + 3, y0 + k * lh + 5), ln, font=f, fill=(0, 0, 0, 230))
    sh = sh.filter(ImageFilter.GaussianBlur(7))
    if style in ("big", "mid", "list"):
        maxw = max(d.textlength(ln, font=f) for ln in lines)
        box = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(box).rounded_rectangle([(W - maxw) / 2 - 36, y0 - 26, (W + maxw) / 2 + 36, y0 + total + 14],
                                              radius=28, fill=(10, 8, 6, 150))
        im.alpha_composite(box)
    im.alpha_composite(sh)
    d = ImageDraw.Draw(im)
    for k, ln in enumerate(lines):
        if style == "brand" and k == 1:
            f2 = font(MONT, 40, 600)
            tw2 = d.textlength(ln, font=f2)
            d.text(((W - tw2) / 2, y0 + k * lh + 12), ln, font=f2, fill=(240, 220, 200, 255))
            continue
        tw = d.textlength(ln, font=f)
        d.text(((W - tw) / 2, y0 + k * lh), ln, font=f, fill=(255, 255, 255, 255),
               stroke_width=2 if style in ("big", "mid", "list") else 0, stroke_fill=(0, 0, 0, 160))
    if style in ("name", "brand"):
        yy = y0 + total + 10
        d.rectangle([W / 2 - 50, yy, W / 2 + 50, yy + 5], fill=ACCENT + (255,))
    im.save(path)


def overlay_png(path):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for y in range(H):
        a = 0
        if y > H * 0.45:
            a = int(200 * ((y - H * 0.45) / (H * 0.55)) ** 1.3)
        if y < 260:
            a = max(a, int(120 * (1 - y / 260)))
        od.line([(0, y), (W, y)], fill=(8, 6, 5, a))
    ft = font(MONT, 30, 700)
    tag, sp = "BİR GÜN BİR İSİM", 5
    x = (W - (sum(od.textlength(c, font=ft) + sp for c in tag) - sp)) / 2
    for c in tag:
        od.text((x, 92), c, font=ft, fill=(245, 235, 220, 230))
        x += od.textlength(c, font=ft) + sp
    od.rectangle([W / 2 - 28, 140, W / 2 + 28, 143], fill=ACCENT + (255,))
    ov.save(path)


def fetch(url, dest):
    if os.path.exists(url):
        return url
    sep = "&" if "?" in url else "?"
    if "images.unsplash.com" in url and "w=" not in url:
        url = url + sep + "w=1600"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as fh:
        fh.write(r.read())
    return dest


def main(spec_path):
    spec = json.load(open(spec_path, encoding="utf-8"))
    lines, voice = spec["lines"], spec["voice"]
    tmp = tempfile.mkdtemp(prefix="bgbi_")
    imgs = [fetch(u, os.path.join(tmp, f"img{i}.jpg")) for i, u in enumerate(spec["images"])]
    if spec.get("cuts"):  # elle verilen satır sınırları (saniye); len(lines)-1 adet
        END = round(duration(voice) + 0.6, 2)
        cuts = [0.0] + spec["cuts"] + [END]
    else:
        cuts, END = boundaries(voice, len(lines))
    print("satır sınırları:", cuts)

    # sahneler: aynı görseli kullanan ardışık satırlar tek sahne
    scenes = []
    for i, ln in enumerate(lines):
        a, b = cuts[i], cuts[i + 1]
        if scenes and scenes[-1][0] == ln["image"]:
            scenes[-1][2] = b
        else:
            scenes.append([ln["image"], a, b])

    clips = []
    for n, (img, a, b) in enumerate(scenes):
        frames = int(round((b - a) * FPS))
        z = "min(1.0+0.0009*on,1.25)" if n % 2 == 0 else "max(1.25-0.0009*on,1.0)"
        vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
              f"eq=saturation=0.85:contrast=1.05,format=yuv420p")
        out = os.path.join(tmp, f"k{n}.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", imgs[img], "-vf", vf,
                        "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out], check=True)
        clips.append(out)
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as fh:
        for c in clips:
            fh.write(f"file '{c}'\n")
    base = os.path.join(tmp, "base.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base], check=True)

    ov = os.path.join(tmp, "overlay.png"); overlay_png(ov)
    inputs = ["-i", base, "-i", voice, "-loop", "1", "-i", ov]
    for i, ln in enumerate(lines):
        p = os.path.join(tmp, f"c{i:02d}.png"); caption_png(p, ln["caption"], ln.get("style", "mid"))
        inputs += ["-loop", "1", "-i", p]
    fc = "[0:v][2:v]overlay=0:0:shortest=1[v0];"
    last = "v0"
    for i in range(len(lines)):
        a, b = cuts[i], cuts[i + 1]
        fc += f"[{i+3}:v]format=rgba,fade=t=in:st={a}:d=0.15:alpha=1[c{i}];"
        fc += f"[{last}][c{i}]overlay=0:0:enable='between(t,{a},{b-0.02})':shortest=1[v{i+1}];"
        last = f"v{i+1}"
    fc += f"[{last}]fade=t=out:st={END-0.5}:d=0.5,format=yuv420p[vout]"
    os.makedirs(os.path.join(ROOT, "videos"), exist_ok=True)
    out = os.path.join(ROOT, "videos", f"{spec['slug']}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc,
                    "-map", "[vout]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                    "-maxrate", "4M", "-bufsize", "8M", "-c:a", "aac", "-b:a", "128k", "-af", "apad",
                    "-t", str(END), "-movflags", "+faststart", out], check=True)
    print("çıktı:", out, f"{os.path.getsize(out)/1e6:.1f} MB", f"{END:.1f} sn")


if __name__ == "__main__":
    main(sys.argv[1])
