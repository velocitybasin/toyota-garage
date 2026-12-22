"""icon.ico for the .exe: a red rounded square with an open book"""
from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(204, 0, 0, 255))
d.polygon([(48, 72), (124, 88), (124, 196), (48, 180)], fill="white")
d.polygon([(208, 72), (132, 88), (132, 196), (208, 180)], fill="white")
for y in (108, 128, 148):
    d.line((62, y, 112, y + 10), fill=(204, 0, 0, 255), width=6)
    d.line((194, y, 144, y + 10), fill=(204, 0, 0, 255), width=6)
img.save("icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
