"""Replaces the focused field's content. adb cannot type accents: they are
stripped. Usage: python3 scripts/android/type.py "text"

MyPanditji (1 Dec 2026): one long `input text` lost characters on the emulator
("Best griha prav", "Kya mera apna pandit"), so testers were judged on cut
questions. The text now goes in short pieces with a pause between them, and the
box is read back afterwards: a mismatch is printed so the tester can see it."""
import os, re, subprocess, sys, time, unicodedata

t = unicodedata.normalize("NFKD", sys.argv[1]).encode("ascii", "ignore").decode()
log = os.environ.get("ECR_ACTION_LOG")
if log:  # one note for the whole typing, instead of one per key (see scripts/android/shim/adb)
    try:
        with open(log, "a", encoding="utf-8") as f:
            f.write("0\ttype\t" + t.replace("\t", " ").replace("\n", " ") + "\n")
    except OSError:
        pass
env = dict(os.environ, ECR_SHIM_QUIET="1")
PIECE = 8      # characters per `input text`: longer pieces were cut on the emulator
pause = 0.25   # seconds between pieces, so the keyboard keeps up


def adb(*a, capture=False):
    return subprocess.run(["adb", "shell", *a], env=env, capture_output=capture, text=True)


def esc(s):
    return re.sub(r"([\\'\"`$&|;<>()*~#])", r"\\\1", s).replace(" ", "%s")


def box_text():
    """The focused text box's content, read from the screen's accessibility tree (None if it cannot be read)."""
    adb("uiautomator", "dump", "/sdcard/pj_type.xml", capture=True)
    xml = adb("cat", "/sdcard/pj_type.xml", capture=True).stdout or ""
    for node in re.findall(r"<node [^>]*>", xml):
        if 'focused="true"' in node and "EditText" in node:
            m = re.search(r' text="([^"]*)"', node)
            if m:
                return (m.group(1).replace("&quot;", '"').replace("&apos;", "'").replace("&lt;", "<")
                        .replace("&gt;", ">").replace("&amp;", "&"))
    return None


def clear_and_type(text, wait):
    adb("input", "keyevent", "KEYCODE_MOVE_END")
    adb("input", "keyevent", *(["67"] * 250))  # clear what was there
    for i in range(0, len(text), PIECE):
        adb("input", "text", esc(text[i:i + PIECE]))
        time.sleep(wait)


clear_and_type(t, pause)
seen = box_text()
if seen is not None and seen.strip() != t.strip():
    time.sleep(1)
    clear_and_type(t, 0.6)  # one slower retry
    seen = box_text()
if seen is None or seen.strip() == t.strip():
    print("typed: check it on the next screenshot")
else:
    print("WARNING: the box shows something else than what you typed. It shows: " + seen[:300])
