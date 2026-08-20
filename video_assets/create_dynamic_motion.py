from pathlib import Path
import math
import subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dynamic_motion_graphics.mp4"
W, H, FPS = 1280, 720, 30
DURATION = 16
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
font_big = ImageFont.truetype(FONT, 38)
font_mid = ImageFont.truetype(FONT, 23)
font_small = ImageFont.truetype(FONT, 16)

# Fixed system-like palette and stable geometry; only nodes, pulses, and small traces move.
BG = (5, 13, 22)
TEAL = (104, 223, 210)
CYAN = (103, 190, 220)
AMBER = (220, 184, 99)
MUTED = (132, 163, 170)
WHITE = (224, 239, 238)

scenes = [
    ("INPUT", "Web     CUI     webhook", "events enter a local process"),
    ("CORE", "tick     prompt     state     act", "a loop connects model output and state"),
    ("EXECUTOR", "permission     tools     sandbox", "actions pass through checks"),
    ("ALPHA", "memory     logs     configuration", "implementation first, limits visible"),
]

def ease(x):
    return x * x * (3 - 2 * x)

def point_on_segment(a, b, p):
    p = p % 1.0
    q = ease(p)
    return (a[0] + (b[0]-a[0])*q, a[1] + (b[1]-a[1])*q)

def draw_text(draw, xy, text, font, fill, anchor=None):
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)

def scene_frame(scene_idx, t):
    image = Image.new("RGB", (W, H), BG)
    glow = Image.new("RGBA", (W, H), (0,0,0,0))
    gd = ImageDraw.Draw(glow)
    draw = ImageDraw.Draw(image)
    # restrained grid: meaningfully suggests system coordinates, not decoration.
    for x in range(80, W, 120):
        draw.line((x, 90, x, H-70), fill=(10, 28, 38), width=1)
    for y in range(120, H-70, 100):
        draw.line((60, y, W-60, y), fill=(10, 28, 38), width=1)

    phase = (t / 4.0)
    if scene_idx == 0:
        core = (640, 360)
        inputs = [(170, 190), (170, 360), (170, 530)]
        labels = [(118, 177, "WEB"), (118, 347, "CUI"), (92, 517, "WEBHOOK")]
        for a in inputs:
            draw.line((*a, *core), fill=(45, 103, 110), width=3)
            for k in range(2):
                px, py = point_on_segment(a, core, phase*0.45 + k*0.5)
                gd.ellipse((px-7,py-7,px+7,py+7), fill=(*TEAL, 230))
        draw.ellipse((core[0]-48, core[1]-48, core[0]+48, core[1]+48), outline=TEAL, width=3)
        draw.ellipse((core[0]-16, core[1]-16, core[0]+16, core[1]+16), fill=TEAL)
        for x,y,label in labels:
            draw_text(draw,(x,y),label,font_small,MUTED)
        draw_text(draw,(80,86),"INPUT",font_big,WHITE)
        draw_text(draw,(80,140),"Web / CUI / webhook",font_mid,MUTED)
        draw_text(draw,(80,650),"events enter a local process",font_mid,WHITE)
    elif scene_idx == 1:
        nodes = [(160,360),(390,360),(640,360),(890,360),(1120,360)]
        labels = ["TICK","PROMPT","STATE","ACT","EXECUTOR"]
        for i in range(len(nodes)-1):
            draw.line((*nodes[i], *nodes[i+1]), fill=(47, 108, 116), width=3)
            for k in range(2):
                px,py=point_on_segment(nodes[i],nodes[i+1],phase*0.4+k*0.5)
                gd.ellipse((px-6,py-6,px+6,py+6),fill=(*CYAN,230))
        for (x,y),label in zip(nodes,labels):
            r=34 if label not in ("STATE","EXECUTOR") else 43
            color=TEAL if label in ("TICK","ACT") else CYAN
            draw.rounded_rectangle((x-r,y-r,x+r,y+r), radius=8, outline=color, width=3)
            draw_text(draw,(x,y),label,font_small,WHITE,anchor="mm")
        draw_text(draw,(80,86),"CORE",font_big,WHITE)
        draw_text(draw,(80,140),"tick / prompt / state / act",font_mid,MUTED)
        draw_text(draw,(80,650),"a loop connects model output and state",font_mid,WHITE)
    elif scene_idx == 2:
        act=(150,360); gates=[(430,250),(650,360),(870,250)]; out=(1120,360)
        pts=[act]+gates+[out]
        for i in range(len(pts)-1):
            draw.line((*pts[i],*pts[i+1]), fill=(52,100,107), width=3)
            for k in range(2):
                px,py=point_on_segment(pts[i],pts[i+1],phase*0.38+k*0.5)
                gd.ellipse((px-6,py-6,px+6,py+6),fill=(*AMBER,230))
        for (x,y),label in zip(pts,["ACT","PERMISSION","TOOLS","SANDBOX","EXECUTE"]):
            if label in ("PERMISSION","TOOLS","SANDBOX"):
                poly=[(x,y-48),(x+58,y),(x,y+48),(x-58,y)]
                draw.polygon(poly, outline=AMBER)
            else:
                draw.rounded_rectangle((x-46,y-34,x+46,y+34),radius=7,outline=TEAL,width=3)
            draw_text(draw,(x,y),label,font_small,WHITE,anchor="mm")
        draw_text(draw,(80,86),"EXECUTOR",font_big,WHITE)
        draw_text(draw,(80,140),"permission / tools / sandbox",font_mid,MUTED)
        draw_text(draw,(80,650),"actions pass through checks",font_mid,WHITE)
    else:
        core=(430,350); stores=[(830,190),(830,350),(830,510)]
        names=["MEMORY","EVENT LOG","CONFIG"]
        for i,(x,y) in enumerate(stores):
            draw.line((*core,x,y),fill=(45,103,110),width=3)
            for k in range(2):
                px,py=point_on_segment(core,(x,y),phase*0.35+k*0.5)
                gd.ellipse((px-6,py-6,px+6,py+6),fill=(*TEAL,230))
            draw.rounded_rectangle((x-72,y-28,x+72,y+28),radius=7,outline=CYAN,width=3)
            draw_text(draw,(x,y),names[i],font_small,WHITE,anchor="mm")
        draw.ellipse((core[0]-55,core[1]-55,core[0]+55,core[1]+55),outline=TEAL,width=3)
        draw.ellipse((core[0]-18,core[1]-18,core[0]+18,core[1]+18),fill=TEAL)
        draw_text(draw,(80,86),"ALPHA",font_big,WHITE)
        draw_text(draw,(80,140),"memory / logs / configuration",font_mid,MUTED)
        draw_text(draw,(80,650),"implementation first, limits visible",font_mid,WHITE)
        draw_text(draw,(1010,650),"VIGIL",font_mid,TEAL)
    glow = glow.filter(ImageFilter.GaussianBlur(12))
    image = Image.alpha_composite(image.convert("RGBA"), glow).convert("RGB")
    # keep labels crisp above glow
    draw = ImageDraw.Draw(image)
    if scene_idx == 0:
        draw_text(draw,(80,86),"INPUT",font_big,WHITE)
        draw_text(draw,(80,140),"Web / CUI / webhook",font_mid,MUTED)
        draw_text(draw,(80,650),"events enter a local process",font_mid,WHITE)
    elif scene_idx == 1:
        draw_text(draw,(80,86),"CORE",font_big,WHITE)
        draw_text(draw,(80,140),"tick / prompt / state / act",font_mid,MUTED)
        draw_text(draw,(80,650),"a loop connects model output and state",font_mid,WHITE)
    elif scene_idx == 2:
        draw_text(draw,(80,86),"EXECUTOR",font_big,WHITE)
        draw_text(draw,(80,140),"permission / tools / sandbox",font_mid,MUTED)
        draw_text(draw,(80,650),"actions pass through checks",font_mid,WHITE)
    else:
        draw_text(draw,(80,86),"ALPHA",font_big,WHITE)
        draw_text(draw,(80,140),"memory / logs / configuration",font_mid,MUTED)
        draw_text(draw,(80,650),"implementation first, limits visible",font_mid,WHITE)
        draw_text(draw,(1010,650),"VIGIL",font_mid,TEAL)
    return image

frames_dir = ROOT / "dynamic_frames"
frames_dir.mkdir(exist_ok=True)
for n in range(DURATION * FPS):
    scene_idx = min(n // (4 * FPS), 3)
    t = (n % (4 * FPS)) / FPS
    frame = scene_frame(scene_idx, t)
    frame.save(frames_dir / f"frame_{n:05d}.png")

subprocess.run([
    "ffmpeg", "-y", "-framerate", str(FPS), "-i", str(frames_dir / "frame_%05d.png"),
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19", "-movflags", "+faststart", str(OUT)
], check=True)
print(OUT)
