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
    # the second and third tester of each feature (2 Dec 2026)
    "Kolhapur": (16.7050, 74.2433), "Kolkata": (22.5726, 88.3639), "Dhanbad": (23.7957, 86.4304), "Guwahati": (26.1445, 91.7362),
    "Visakhapatnam": (17.6868, 83.2185), "Deoria": (26.5024, 83.7791), "Kota": (25.2138, 75.8648), "Mangaluru": (12.9141, 74.8560),
    "Rajkot": (22.3039, 70.8022), "Dehradun": (30.3165, 78.0322), "Coimbatore": (11.0168, 76.9558),
    "Thiruvananthapuram": (8.5241, 76.9366), "Darbhanga": (26.1542, 85.8918), "Nagpur": (21.1458, 79.0882),
    "Bhubaneswar": (20.2961, 85.8245), "Jodhpur": (26.2389, 73.0243), "Vijayawada": (16.5062, 80.6480),
    "Prayagraj": (25.4358, 81.8463), "Durgapur": (23.5204, 87.3119), "Madurai": (9.9252, 78.1198), "Surat": (21.1702, 72.8311),
    "Amritsar": (31.6340, 74.8723), "Bhagalpur": (25.2425, 86.9842), "Jhajjar": (28.6063, 76.6565), "Siliguri": (26.7271, 88.3953),
    "Panaji": (15.4909, 73.8278), "Agra": (27.1767, 78.0081), "Raipur": (21.2514, 81.6296),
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
