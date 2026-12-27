"""Render a captioned three-minute replay of the saved CLI and database evidence."""

import json
import subprocess
import textwrap
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".runtime/video"
OUT.mkdir(parents=True, exist_ok=True)
source = json.loads((ROOT / "evidence/demo.json").read_text(encoding="utf8"))
calls = {r["visit"]: r["history"] for r in source["runs"]}


def turns(v, start=0):
    return [line for e in calls[v][start:] for line in ["> " + e["input"], e["reply"]]]


def last(v):
    return calls[v][-1]["reason"]


dbdoc = json.loads((ROOT / "evidence/mongo-example.json").read_text(encoding="utf8"))
hi = json.loads((ROOT / "evidence/hindi-call.json").read_text(encoding="utf8"))
schedule = source["schedule"]
scenes = [
    (
        "Tomorrow’s service desk",
        [
            "10 booked visits",
            "3 technicians × 4 service windows",
            "4 customers on the waiting list",
            "python -m repair.cli demo",
            "Campaign  " + source["campaign"],
        ],
        "Every customer in this recorded run is fictional. The same command starts a fresh mock day. The simulator reads keypad and text events, just as a phone adapter would.",
    ),
    (
        "From input to decision",
        [
            "Calling agent   →   detail agent   →   decision agent",
            "Free text   →   local Qwen   →   validated JSON",
            "Customer question   →   multilingual FAQ retrieval",
            "Unresolved visit   →   saved human-review interrupt",
            "PostgreSQL tables",
            "slots(id, technician_id, service_date, time_window)",
            "reservations(id, visit_id, slot_id, active)",
            "Unique among active rows: slot_id and visit_id independently",
        ],
        "LangGraph routes each event. The language model extracts facts from Hindi or English. Booking decisions run in Python and are committed in PostgreSQL.",
    ),
    (
        "Wrong key and no answer",
        turns(1) + turns(2),
        "Visit one receives a second chance after pressing seven. Visit two never answers. Both original reservations remain in the schedule.",
    ),
    (
        "A confirmation changes",
        turns(3),
        "The initial confirmation and the later statement are both stored. Being away is not permission to cancel. The agent asks what the customer wants to do.",
    ),
    (
        "Vague time and a full window",
        turns(4, 1)[:2] + turns(5, 1),
        "The agent asks for an exact time when the reply is vague. When the requested window is full, it offers real alternatives and waits for the customer’s choice.",
    ),
    (
        "Burning smell and contact preference",
        turns(6, 1) + turns(8),
        "A burning smell receives priority review. A request to stop calls updates contact permission immediately and preserves the existing appointment for review.",
    ),
    (
        "The price list has a limit",
        turns(7, 1)
        + [
            'db.call_runs.find({"handoffs.0": {$exists: true}}, {visit: 1, handoffs: 1})',
            "Saved document (projected fields)",
            json.dumps(
                {
                    "visit": dbdoc["visit"],
                    "handoffs": [
                        {
                            "reason": dbdoc["handoffs"][0]["reason"],
                            "priority": dbdoc["handoffs"][0]["priority"],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            "Retrieved entries: "
            + ", ".join(
                e["id"] for e in dbdoc["decisions"][-1]["evidence"] if "id" in e
            ),
        ],
        "The FAQ contains an inspection fee. It cannot establish the full repair cost. The agent records the retrieved evidence and sends the unanswered question to a person.",
    ),
    (
        "Hindi input, structured details",
        turns(9, 1)
        + [f"{k}  =  {v}" for k, v in hi["extractions"][-1].items() if v is not None],
        "This is the customer’s original Hindi reply and the extraction saved in MongoDB. The current reservation supplies the meaning of the same time.",
    ),
    (
        "Cancellation to waitlist",
        turns(10)
        + turns(11)
        + (ROOT / "docs/schedule.sql").read_text().strip().splitlines(),
        "A cancellation releases a slot. The earliest waiting customer with compatible availability receives an offer. Only an explicit acceptance creates their reservation.",
    ),
    (
        "Tomorrow’s schedule",
        ["TECHNICIAN     WINDOW             VISIT   STATUS"]
        + [
            f"{r['technician']:<12}  {r['time_window']}      {r['visit']:02}    {r['status']}"
            for r in schedule
        ],
        "This is the saved SQL schedule from this campaign. Unconfirmed and human-review bookings remain visible. A unique database index protects every active technician slot.",
    ),
]


def font(name, size):
    return ImageFont.truetype(str(Path("C:/Windows/Fonts") / name), size)


head = font("segoeuib.ttf", 46)
body = font("Nirmala.ttc", 25)
mono = font("consola.ttf", 22)
small = font("segoeui.ttf", 23)
label = font("segoeuib.ttf", 19)


def draw_lines(draw, lines, y, face, width, lineheight):
    for line in lines:
        for part in textwrap.wrap(line, width, replace_whitespace=False) or [""]:
            draw.text((76, y), part, font=face, fill="#e3eae6")
            y += lineheight
        y += 4
    return y


for i, (title, lines, caption) in enumerate(scenes):
    img = Image.new("RGB", (1280, 720), "#101d1c")
    d = ImageDraw.Draw(img)
    d.text(
        (64, 35),
        "REPAIR OPERATIONS    /    MOCK CALL REPLAY",
        font=label,
        fill="#93d8b1",
    )
    d.text((64, 73), title, font=head, fill="#ffffff")
    d.rounded_rectangle((52, 151, 1228, 535), radius=15, fill="#192d2a")
    if i == 9:
        draw_lines(d, lines, 162, mono, 85, 23)
    else:
        draw_lines(d, lines, 171, body, 86, 32)
    for j, line in enumerate(textwrap.wrap(caption, 96)):
        d.text((65, 552 + j * 32), line, font=small, fill="#e5eee8")
    d.rectangle((64, 677, 1216, 682), fill="#304c44")
    d.rectangle((64, 677, 64 + int(1152 * (i + 1) / len(scenes)), 682), fill="#88efbd")
    img.save(OUT / f"{i:02}.png")
# Ten chapters at eighteen seconds each, with a selectable subtitle track.
sub = []


def stamp(s):
    return f"00:{s // 60:02}:{s % 60:02},000"


for i, (_, _, c) in enumerate(scenes):
    sub.append(f"{i + 1}\n{stamp(18 * i)} --> {stamp(18 * (i + 1))}\n{c}\n")
(OUT / "captions.srt").write_text("\n".join(sub), encoding="utf8")
(OUT / "narration.json").write_text(
    json.dumps([c for _, _, c in scenes]), encoding="utf8"
)
subprocess.run(
    ["pwsh", "-NoProfile", "-File", str(ROOT / "tools/narrate.ps1")], check=True
)
with wave.open(str(OUT / "narration.wav"), "wb") as mixed:
    for i in range(len(scenes)):
        with wave.open(str(OUT / f"voice-{i:02}.wav"), "rb") as clip:
            if i == 0:
                mixed.setparams(clip.getparams())
            size = 18 * clip.getframerate()
            if clip.getnframes() > size:
                raise ValueError(f"Chapter {i} narration exceeds 18 seconds")
            mixed.writeframes(clip.readframes(clip.getnframes()))
            mixed.writeframes(
                bytes(
                    (size - clip.getnframes())
                    * clip.getsampwidth()
                    * clip.getnchannels()
                )
            )
subprocess.run(
    [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-framerate",
        "1/18",
        "-i",
        str(OUT / "%02d.png"),
        "-i",
        str(OUT / "captions.srt"),
        "-i",
        str(OUT / "narration.wav"),
        "-map",
        "0:v",
        "-map",
        "1:s",
        "-map",
        "2:a",
        "-c:a",
        "aac",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-r",
        "12",
        "-pix_fmt",
        "yuv420p",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=eng",
        "-t",
        "180",
        "-movflags",
        "+faststart",
        str(ROOT / "evidence/demo.mp4"),
    ],
    check=True,
)
