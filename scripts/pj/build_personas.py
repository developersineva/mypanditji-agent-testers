"""Adds the MyPanditji people (scripts/pj/people.json, a copy of tools/ai-testers/personas.json) to personas.json as pj_<name>.
Run from the repo root after people.json changes: python3 scripts/pj/build_personas.py   (it replaces its own rows, keeps the rest)

The row holds only what scripts/matrix.py reads (device, locale, geo). The person's own text is NOT here: the agent reads personas.json,
and every person would see all the others. It is written for that one phone, at run time, into results/<persona>/task.txt
(scripts/pj/make_task.py), from people.json, which the agent is not allowed to read."""
import json

CITY = {  # lat, lon
    "Delhi": (28.6139, 77.2090), "Pune": (18.5204, 73.8567), "Jaipur": (26.9124, 75.7873), "Ludhiana": (30.9010, 75.8573),
    "Indore": (22.7196, 75.8577), "Mumbai": (19.0760, 72.8777), "Ahmedabad": (23.0225, 72.5714), "Thane": (19.2183, 72.9781),
    "Hyderabad": (17.3850, 78.4867), "Lucknow": (26.8467, 80.9462), "Chandigarh": (30.7333, 76.7794), "Bengaluru": (12.9716, 77.5946),
    "Kanpur": (26.4499, 80.3319), "Patna": (25.5941, 85.1376), "Chennai": (13.0827, 80.2707), "Varanasi": (25.3176, 82.9739),
    "Bhopal": (23.2599, 77.4126), "Gurugram": (28.4595, 77.0266),
}
NL = "\n"
DEVICE = '{"name": "Pixel 6, Android 14", "profile": "pixel_6", "android_api": 34, "font_scale": 1.0, "theme": "light"}'
people = json.load(open("scripts/pj/people.json", encoding="utf-8"))
text = open("personas.json", encoding="utf-8").read()
cut = text.find("," + NL + "  {" + NL + '    "id": "pj_')  # an earlier run: drop its rows, keep everything before them
head = text[:cut] if cut != -1 else text.rstrip().removesuffix("]").rstrip()
out = []
for p in people:
    lat, lon = CITY.get(p["lives"], CITY["Delhi"])
    row = {
        "id": "pj_" + p["id"].rsplit("_", 1)[0],
        "source_id": p["id"],
        "platform": "android",
        "profile": "A MyPanditji test person. Who you are is in results/<your id>/task.txt, not here.",
        "goal": "Use the app for the one thing you came for, as that person would.",
        "locale": "en-IN",  # an Indian phone; the keyboard still types English letters only
        "geo": [lat, lon],
    }
    body = ("," + NL).join(f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in row.items())
    out.append("  {" + NL + body + "," + NL + '    "device": ' + DEVICE + NL + "  }")
with open("personas.json", "w", encoding="utf-8", newline=NL) as f:
    f.write(head + "," + NL + ("," + NL).join(out) + NL + "]" + NL)
print(len(out), "pj personas")
