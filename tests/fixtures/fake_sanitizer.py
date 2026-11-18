"""fake sanitizer for testing the inventory masking. All values are FAKE."""
import re, socket, getpass, os
MY_NAMES = ["zorblax", "quuxington", "fakeuser99"]
HOSTS = {"fakehost-alpha": "<HOST>", "zorblax-pc": "<HOST>"}
SECRET_WORD = "plughmagic"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
HOMEPATH = re.compile(r"/home/zorblax/[^\s]*")
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
def run(t):
    me = getpass.getuser(); h = socket.gethostname()
    t = EMAIL.sub("<EMAIL>", t)
    t = re.sub(r"\bpassword=\S+", "password=<SECRET>", t)
    return t.replace(me, "<USER>").replace(h, "<HOST>")
