import base64, io, os, sys
os.environ["SAFECHAT_DRYRUN"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server
from PIL import Image, ImageDraw, ImageFont

server.startup_canary(); print("canary: ok")
r = server.prepare({"text": "mail jane.doe@example.com pw=hunter2secret ip 10.20.30.40", "files": [
    {"name": "my-secret-name.log", "data": base64.b64encode(b"token: abc123xyz789 host 192.168.1.9").decode()}]})
t = r["text"]
assert "jane.doe" not in t and "hunter2secret" not in t and "abc123xyz789" not in t and "10.20.30.40" not in t, t
assert "my-secret-name" not in t
print("text/file redaction: ok, placeholders:", r["redactions"])

def mkimg(dark):
    im = Image.new("RGB", (900, 260), (20, 20, 20) if dark else (255, 255, 255))
    try: f = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans.ttf", 34)
    except Exception: f = ImageFont.load_default(size=34)
    d = ImageDraw.Draw(im); fg = (240, 240, 240) if dark else (0, 0, 0)
    d.text((20, 20), "Hello this is a harmless line", fill=fg, font=f)
    d.text((20, 90), "contact jane.doe@example.com", fill=fg, font=f)
    d.text((20, 160), "server at 192.168.77.5 today", fill=fg, font=f)
    return im
def _ocr_ok():
    try: server._tesseract_tsv(Image.new("RGB",(50,50),"white"),3); return True
    except server.OcrError: return False
OCR = _ocr_ok()
if not OCR:
    buf = io.BytesIO(); mkimg(False).save(buf, "PNG")
    try: server.prepare({"text":"x","files":[{"name":"x.png","data":base64.b64encode(buf.getvalue()).decode()}]}); print("FAIL-CLOSED: FAILED (image passed without OCR)")
    except server.UserError: print("OCR unavailable -> image blocked (fail-closed): ok")
for dark in ((False, True) if OCR else ()):
    buf = io.BytesIO(); mkimg(dark).save(buf, "PNG")
    r = server.prepare({"text": "see image", "files": [{"name": "x.png", "data": base64.b64encode(buf.getvalue()).decode()}]})
    im = r["images"][0]
    img = Image.open(io.BytesIO(base64.b64decode(im["b64"]))).convert("L")
    def dark_frac(y0, y1):
        c = img.crop((20, y0, 800, y1)); px = list(c.getdata())
        return sum(1 for p in px if p < 30) / len(px)
    print("dark=%s auto_boxes=%d  row2 black=%.2f row3 black=%.2f" % (dark, im["auto_boxes"], dark_frac(95, 135), dark_frac(165, 205)))

# ack enforcement
server.PREP["t1"]={"text":"x","images":[Image.new("RGB",(10,10))],"t":0}
try:
    server.send({"id": "t1", "ack": [False], "boxes": []}); print("ACK ENFORCEMENT: FAILED")
except server.UserError as e: print("ack enforcement: ok ->", e)
r = server.prepare({"text": "hi", "files": []})
out = server.send({"id": r["id"], "ack": [], "boxes": []})
print("dryrun send ok:", "hi" in out["reply"])
# non-text binary rejected
try: server.prepare({"text": "", "files": [{"name": "a.bin", "data": base64.b64encode(bytes(range(256))).decode()}]}); print("BINARY: FAILED")
except server.UserError as e: print("binary rejected: ok")
