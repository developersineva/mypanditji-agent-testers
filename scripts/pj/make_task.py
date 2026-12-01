"""Writes results/<PERSONA>/task.txt: the whole task of one MyPanditji tester, with the phone's own clock in it.
Same text as tools/ai-testers/next_tester.py of the founder's kit (the person is the same JSON, minus the id); only the lines about
the brief, the phone command and the notes file name this runner's paths. Run by setup_phone.sh after the phone's time is set."""
import json
import os
import shlex
import subprocess
import sys

persona = os.environ["PERSONA"]
here = os.path.dirname(os.path.abspath(__file__))
people = json.load(open(os.path.join(here, "people.json"), encoding="utf-8"))
person = next(p for p in people if "pj_" + p["id"].rsplit("_", 1)[0] == persona)
tid = persona

clock = subprocess.run([*shlex.split(os.environ.get("ADB", "adb")), "shell", 'date "+%H %M %A %d %B %Y"'], capture_output=True, text=True, timeout=30).stdout.split()
hour, minute, rest = int(clock[0]), int(clock[1]), " ".join(clock[2:])
h12 = hour % 12 or 12
ampm = "am" if hour < 12 else "pm"
when = f"about {h12}:{minute:02d} {ampm} on {rest}"
if hour < 6:
    why = "you woke up early and could not fall asleep again, so you picked up your phone"
elif hour < 12:
    why = "you have a quiet moment with your tea before the day starts"
elif hour < 17:
    why = "you have some time to yourself this afternoon"
else:
    why = "you have some time to yourself this evening"

task = f"""First read your brief, the only file you may open besides your own pictures:
briefs/mypanditji.md

Your phone tools are the ones in the brief. Your ID for the screen command is: results/{tid}
This is your FIRST visit (visit 1). It is now {when} ({why}).
Your notes file (the one file you may write, at the end): results/{tid}/visit1.md

You are this person (everything you know about yourself; you know nothing about the app):

{json.dumps({k: v for k, v in person.items() if k != 'id'}, ensure_ascii=False)}

The app has just been installed and is open on your phone. Start by taking picture 01. When the visit is over, write your notes file, and end with the three-line message the brief asks for."""
os.makedirs(f"results/{tid}", exist_ok=True)
with open(f"results/{tid}/task.txt", "w", encoding="utf-8") as f:
    f.write(task)
print(f"task written for {tid}, {len(task)} characters")
