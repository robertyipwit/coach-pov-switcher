"""Dev helper: publishes 5 fake NDI player feeds (moving test pattern) on this machine."""
import sys, time, threading
import numpy as np
import NDIlib as ndi

NAMES = sys.argv[1:] or ["NE-22012026135 (Screen 1)", "NE-22012026139 (Screen 1)",
                         "SATO-COMPUTAH (Screen 1)", "CAPS (Screen 1)", "DESKTOP-CKSFGSB (Screen 1)"]
COLORS = [(40,40,220),(40,200,40),(220,120,30),(200,40,200),(30,200,220)]  # BGR
W, H, FPS = 1920, 1080, 60

def run(name, color):
    s = ndi.SendCreate(); s.ndi_name = name; s.clock_video = True
    snd = ndi.send_create(s)
    img = np.zeros((H, W, 4), np.uint8); img[..., :3] = color; img[..., 3] = 255
    vf = ndi.VideoFrameV2(); vf.FourCC = ndi.FOURCC_VIDEO_TYPE_BGRX
    vf.frame_rate_N, vf.frame_rate_D = FPS, 1
    i = 0
    while True:
        frame = img.copy()
        x = (i * 12) % (W - 200)
        frame[400:680, x:x+200, :3] = 255           # moving white block
        vf.data = frame
        ndi.send_send_video_v2(snd, vf)
        i += 1

ndi.initialize()
for n, c in zip(NAMES, COLORS):
    threading.Thread(target=run, args=(n, c), daemon=True).start()
print("sending", NAMES, flush=True)
while True: time.sleep(1)
