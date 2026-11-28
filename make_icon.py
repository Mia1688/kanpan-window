"""產生程式圖示：icon.ico（exe 用）與 static/icon.png（網頁分頁圖示）"""
import os

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024  # 先畫大圖再縮小，邊緣較平滑


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # 背景：深藍漸層圓角方塊
    bg = Image.new("RGBA", (S, S))
    top, bottom = (24, 38, 64, 255), (10, 14, 22, 255)
    bd = ImageDraw.Draw(bg)
    for y in range(S):
        bd.line([(0, y), (S, y)], fill=lerp(top, bottom, y / S))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([24, 24, S - 24, S - 24], radius=220, fill=255)
    img.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(img)

    # 淡格線（用疊圖方式混色，避免直接寫入半透明像素造成破洞）
    grid = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for gy in (330, 520, 710):
        gd.line([(150, gy), (S - 150, gy)], fill=(255, 255, 255, 28), width=6)
    img.alpha_composite(grid)
    d = ImageDraw.Draw(img)

    # K 棒（台股：紅漲綠跌）
    red, green = (255, 77, 94, 255), (31, 199, 126, 255)
    candles = [  # x, 高, 開/收上緣, 開/收下緣, 低, 顏色
        (250, 560, 610, 760, 820, green),
        (420, 430, 480, 660, 720, red),
        (590, 470, 520, 610, 670, green),
        (760, 230, 290, 520, 600, red),
    ]
    for x, hi, b0, b1, lo, c in candles:
        d.line([(x, hi), (x, lo)], fill=c, width=26)
        d.rounded_rectangle([x - 62, b0, x + 62, b1], radius=18, fill=c)

    # 上升趨勢線＋光暈
    pts = [(170, 800), (330, 690), (500, 600), (650, 560), (850, 260)]
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).line(pts, fill=(59, 140, 255, 200), width=60, joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(28))
    img.alpha_composite(glow)
    d = ImageDraw.Draw(img)
    d.line(pts, fill=(120, 180, 255, 255), width=30, joint="curve")
    d.ellipse([850 - 44, 260 - 44, 850 + 44, 260 + 44], fill=(255, 255, 255, 255))
    return img


if __name__ == "__main__":
    big = draw()
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "icon.ico"), sizes=sizes)
    big.resize((128, 128), Image.LANCZOS).save(os.path.join(HERE, "static", "icon.png"))
    big.resize((512, 512), Image.LANCZOS).save(os.path.join(HERE, "icon_preview.png"))
    print("icon.ico / static/icon.png 已產生")
