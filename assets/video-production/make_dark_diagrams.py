from collections import deque
from pathlib import Path
import numpy as np
from PIL import Image

root = Path(__file__).resolve().parent
for name in ("architecture", "core", "executor", "limits"):
    src = root / f"bg_{name}.png"
    dst = root / f"bg_{name}_dark.png"
    image = Image.open(src).convert("RGB")
    arr = np.array(image)
    white = (arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)
    reachable = np.zeros(white.shape, dtype=bool)
    queue = deque()
    h, w = white.shape
    for x in range(w):
        if white[0, x]:
            reachable[0, x] = True
            queue.append((0, x))
        if white[h - 1, x] and not reachable[h - 1, x]:
            reachable[h - 1, x] = True
            queue.append((h - 1, x))
    for y in range(h):
        if white[y, 0] and not reachable[y, 0]:
            reachable[y, 0] = True
            queue.append((y, 0))
        if white[y, w - 1] and not reachable[y, w - 1]:
            reachable[y, w - 1] = True
            queue.append((y, w - 1))
    while queue:
        y, x = queue.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and white[ny, nx] and not reachable[ny, nx]:
                reachable[ny, nx] = True
                queue.append((ny, nx))
    arr[reachable] = (7, 16, 25)
    image = Image.fromarray(arr)
    image.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (1920, 1080), (7, 16, 25))
    canvas.paste(image, ((1920 - image.width) // 2, (1080 - image.height) // 2))
    canvas.save(dst)
    print(dst)
