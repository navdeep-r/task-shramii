import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .store import WINDOWS

MENU = "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule."
DETAILS = "What is the appliance problem, nearby landmark and preferred time window? Hindi or English is welcome."


class State(TypedDict, total=False):
    visit: int
    attempt: str
    eid: str
    raw: str
    phase: str
    mode: str
    offer: int | None
    fields: dict
    extraction: dict
    evidence: list
    tries: int
    invalid: int
    signal: str
    action: str
    message: str
    reason: str
    pending: str
    reviewer: str


def graph(store, model, saver):
    def calling(s):
        store.record(s)
        raw = s["raw"].strip().casefold()
        phase = s.get("phase", "menu")
        update = {"signal": "", "evidence": [], "extraction": {}}

        def signal(value):
            return {**update, "signal": value}

        if re.search(
            r"do not call|don't call|stop calling|दोबारा.{0,12}(फोन|कॉल).{0,6}(न|मत)|कॉल मत",
            raw,
        ):
            return signal("opt_out")
        if re.search(r"burning smell|smell.{0,8}burning|जलने की (गंध|बदबू)|धुआँ", raw):
            return signal("urgent")
        if raw in ("/end", "/no_answer"):
            if phase == "offer":
                return signal("decline")
            return signal(
                "no_answer" if phase == "menu" and raw == "/no_answer" else "incomplete"
            )
        if phase == "offer":
            return signal("allocate" if raw == "1" else "decline")
        if phase == "menu" and raw.isdigit():
            if raw == "2":
                return signal("cancel")
            if raw in ("1", "3"):
                return {
                    **signal("collect"),
                    "mode": "confirm" if raw == "1" else "reschedule",
                    "tries": 0,
                }
            return {**signal("invalid"), "invalid": s.get("invalid", 0) + 1}
        return signal("interpret")

    def detail(s):
        raw = s["raw"]
        window_choice = (
            raw.strip().replace("-", "–").casefold().removesuffix(" please.").strip()
        )
        if window_choice in WINDOWS and s.get("phase") == "details":
            return {
                "fields": {**s.get("fields", {}), "window": window_choice},
                "signal": "details",
                "extraction": {
                    "intent": "details",
                    "language": "en",
                    "window": window_choice,
                    "problem": None,
                    "landmark": None,
                    "question": None,
                },
            }
        try:
            x = model.extract(raw, store.current(s["visit"]), s.get("pending", MENU))
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            return {"signal": "failure", "extraction": {"error": type(err).__name__}}
        fields = dict(s.get("fields", {}))
        explicit = next(
            (w for w in WINDOWS if w.replace("–", "-") in raw.replace("–", "-")), None
        )
        same = re.search(r"same (time|slot|window)|वही समय|उसी समय", raw, re.IGNORECASE)
        vague = re.search(r"maybe|sometime|शायद", raw, re.IGNORECASE)
        if vague or (x.window == "vague" and not explicit and not same):
            fields["window"] = None
        elif (
            explicit
            or same
            or (
                x.window in WINDOWS
                and re.search(
                    r"\d|morning|afternoon|evening|सुबह|दोपहर|शाम", raw, re.IGNORECASE
                )
            )
        ):
            fields["window"] = explicit or (
                store.current(s["visit"]) if same or x.window == "same" else x.window
            )
        for key in ("problem", "landmark"):
            if getattr(x, key):
                fields[key] = getattr(x, key)
        signal = x.intent
        if signal == "cancel" and not re.search(
            r"\bcancel\b|रद्द|कैंसिल", raw, re.IGNORECASE
        ):
            signal = "unclear"
        if signal == "cancel" and re.search(
            r"don't|do not|नहीं|मत|[?？]", raw, re.IGNORECASE
        ):
            signal = "unclear"
        if re.search(r"(not|won't|won’t) be home|घर पर नहीं", raw, re.IGNORECASE):
            signal = "unavailable"
        if signal == "unavailable":
            fields.pop("window", None)
        asks = re.search(
            r"[?？]|\b(how much|how can|can i|what is|what are|do you|is there)\b|कितन|क्या |कैसे|कौन",
            raw,
            re.IGNORECASE,
        )
        question = (
            (
                x.question
                if x.question
                and asks
                and asks.group(0).casefold() in x.question.casefold()
                else raw
            )
            if asks
            else None
        )
        if signal == "question" and not question:
            signal = "details"
        data = x.model_dump()
        data["intent"] = signal
        data["question"] = question
        update = {"extraction": data, "fields": fields, "signal": signal}
        if question and signal not in ("urgent", "opt_out", "unavailable"):
            update["signal"] = "faq"
        if signal in ("confirm", "reschedule"):
            update["mode"] = signal
        return update

    def retrieve(s):
        x = s["extraction"]
        try:
            answer, evidence = model.answer(x["question"], x["language"])
        except (OSError, ValueError, RuntimeError, TimeoutError) as err:
            return {"signal": "failure", "evidence": [{"error": type(err).__name__}]}
        return {
            "signal": "answered" if answer else "unknown",
            "message": answer or "",
            "evidence": evidence,
        }

    def decision(s):
        sig = s["signal"]
        fields = dict(s.get("fields", {}))

        def save(action, why, msg, phase, **updates):
            out = store.apply({**s, "fields": fields}, action, why, msg, phase)
            if out["action"] == "full":
                fields.pop("window", None)
            return {**out, "fields": fields, "pending": out["message"], **updates}

        terminal = {
            "cancel": (
                "The customer explicitly cancelled.",
                "Your visit is cancelled.",
                "done",
            ),
            "opt_out": (
                "The customer withdrew permission for calls.",
                "We will stop calling you. Your booking will be reviewed.",
                "review",
            ),
            "urgent": (
                "The customer reported a possible appliance hazard.",
                "I’m passing this to our priority human service team.",
                "review",
            ),
            "unknown": (
                "The FAQ has no supported answer to the customer’s question.",
                "I don’t have that answer. A team member will review your question.",
                "review",
            ),
            "failure": (
                "Detail processing failed; the existing reservation is preserved.",
                "I couldn’t process that reply. A team member will review it.",
                "review",
            ),
            "incomplete": (
                "The call ended before a clear decision.",
                "Call ended; review requested.",
                "review",
            ),
            "no_answer": (
                "The customer did not answer.",
                "No answer; the reservation is still held.",
                "done",
            ),
            "decline": (
                "The waiting-list offer was not accepted.",
                "Offer closed.",
                "done",
            ),
            "allocate": (
                "The earliest eligible waitlisted customer accepted the offered window.",
                "Your offered visit is booked.",
                "done",
            ),
        }
        if sig in terminal:
            return save(sig, *terminal[sig])
        if sig == "invalid":
            if s["invalid"] >= 2:
                return save(
                    "unclear",
                    "No valid menu choice after a retry.",
                    "A team member will review the booking.",
                    "review",
                )
            return save(
                "retry",
                "The keypad choice was invalid.",
                f"I received {s['raw']}. {MENU}",
                "menu",
            )
        if sig == "collect":
            return save(
                "collect",
                "The customer selected " + s["mode"] + ".",
                DETAILS,
                "details",
            )
        if sig == "unavailable":
            return save(
                "clarify",
                "Availability changed after the original booking.",
                "Would you like to cancel or choose another window?",
                "details",
                mode="reschedule",
                tries=0,
            )
        prefix = s["message"] + " " if sig == "answered" else ""
        if s.get("phase", "menu") == "menu" and sig not in ("confirm", "reschedule"):
            return save(
                "faq" if prefix else "menu",
                "The menu choice is still pending.",
                prefix + MENU,
                "menu",
            )
        if re.search(r"\btomorrow\b|कल", s["raw"], re.IGNORECASE) is None and re.search(
            r"\b(next|monday|tuesday|wednesday|thursday|friday|saturday|sunday|yesterday|today)\b|परसों|अगले|अगली|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}",
            s["raw"],
            re.IGNORECASE,
        ):
            return save(
                "date_review",
                "The request mentions a date outside the fixed demo inventory.",
                "A team member will check the requested date.",
                "review",
            )
        missing = [k for k in ("problem", "landmark", "window") if not fields.get(k)]
        target = fields.get("window")
        current = store.current(s["visit"])
        if target and target != current and target not in store.available():
            fields.pop("window", None)
            return save(
                "full",
                "All technicians are booked in the requested window.",
                "That window is full. Available: "
                + (", ".join(store.available()) or "none")
                + ". Which works for you?",
                "details",
                tries=0,
            )
        if missing:
            if (
                s.get("tries", 0) >= 1
                and not prefix
                and not any(s.get("extraction", {}).get(k) for k in missing)
            ):
                return save(
                    "unclear",
                    "A requested detail remains unresolved after clarification.",
                    "A team member will clarify the visit details.",
                    "review",
                )
            prompt = "Please specify " + ", ".join(missing) + "."
            if "window" in missing:
                offered = (
                    WINDOWS[2:]
                    if re.search(
                        r"after lunch|afternoon|दोपहर", s["raw"], re.IGNORECASE
                    )
                    else WINDOWS
                )
                prompt += " Choose an exact window: " + ", ".join(offered) + "."
            return save(
                "clarify",
                "Some visit details are still missing.",
                prefix + prompt,
                "details",
                tries=0 if prefix else 1,
            )
        action = "move" if target != current else "confirm"
        return save(
            action,
            "Customer supplied the visit details and accepted " + target + ".",
            prefix + "Your visit is confirmed for " + target + ".",
            "done",
        )

    def human(s):
        choice = interrupt(
            {
                "visit": s["visit"],
                "reason": s["reason"],
                "options": ["retain", "cancel"],
            }
        )
        if choice not in ("retain", "cancel"):
            raise ValueError("Review resolution must be retain or cancel")
        eid = s["eid"] + "/review"
        revised = {
            **s,
            "eid": eid,
            "raw": "Reviewer: " + choice,
            "extraction": {},
            "evidence": [],
        }
        store.record(revised)
        result = store.apply(
            revised,
            "cancel" if choice == "cancel" else "retain",
            "Human reviewer chose to " + choice + " the reservation.",
            "Review completed.",
            "done",
        )
        with store.tx() as db:
            db.execute(
                "UPDATE handoffs SET resolution=%s WHERE event_id=%s",
                (choice, s["eid"]),
            )
            if choice == "retain":
                db.execute(
                    "UPDATE visits SET status='reviewed' WHERE id=%s", (s["visit"],)
                )
        return result

    g = StateGraph(State)
    for name, fn in [
        ("calling", calling),
        ("detail", detail),
        ("faq", retrieve),
        ("decision", decision),
        ("human", human),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "calling")
    g.add_conditional_edges(
        "calling",
        lambda s: "detail" if s["signal"] == "interpret" else "decision",
        ["detail", "decision"],
    )
    g.add_conditional_edges(
        "detail",
        lambda s: "faq" if s["signal"] == "faq" else "decision",
        ["faq", "decision"],
    )
    g.add_edge("faq", "decision")
    g.add_conditional_edges(
        "decision", lambda s: "human" if s["phase"] == "review" else END, ["human", END]
    )
    g.add_edge("human", END)
    return g.compile(checkpointer=saver)
