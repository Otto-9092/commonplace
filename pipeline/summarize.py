#!/usr/bin/env python3
"""AI "modern reading" for cards: a plain-English summary + how it applies today (max 100 words).

The original passage is never changed or replaced: summaries live in app/data/summaries/ and the
app shows them in a fold-out section under the passage, labelled as AI-written with the model name.

    COMMONPLACE_API_KEY=sk-ant-...          # your Anthropic API key (set it on the cloud environment)
    python pipeline/summarize.py --sample   # 50 cards x Haiku, Sonnet, Opus -> app/data/summaries/sample.json
                                            # also prints the measured cost and the projected full-library cost

Why COMMONPLACE_API_KEY and not ANTHROPIC_API_KEY: Claude Code cloud sessions keep that name for
their own login and don't pass a user-set ANTHROPIC_API_KEY through to commands. The key is read
explicitly from COMMONPLACE_API_KEY so the script never picks up some other credential by mistake.
"""
from __future__ import annotations
import json, os, random, sys, time, glob, re
from pathlib import Path
from pydantic import BaseModel, Field
import anthropic

ROOT = Path(__file__).resolve().parent.parent
CARDS = ROOT / "app" / "data" / "cards"
OUT = ROOT / "app" / "data" / "summaries"

MODELS = {   # id: (label, $ per 1M input, $ per 1M output, request extras)
    "claude-haiku-5-5": ("Haiku 5.5", 0.10, 0.50, {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}),
    "claude-sonnet-5-5": ("Sonnet 5.5", 2.00, 10.00, {"thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}}),
    # Opus 5.5 can't turn thinking off; low effort keeps the (billed) reasoning short.
    "claude-opus-5-5": ("Opus 5.5", 4.00, 20.00, {"output_config": {"effort": "low"}}),
}

SYSTEM = """You help a busy modern reader get the most out of short passages from classic books
(Stoic philosophy, history, the Harvard Classics). For the passage you are given, write:

1. plain_english: what the passage says, in clear modern English. Keep the author's meaning;
   don't add claims the text doesn't make. If the passage is a fragment of a longer argument,
   say what this part does.
2. use_today: one concrete way the idea could be used in everyday life today (work, family,
   money, health, leadership, dealing with setbacks). Practical, not preachy. If the passage is
   pure narrative or description with no lesson, say briefly why it is still worth knowing.

Rules: together the two parts must be 100 words or fewer (aim for about 45 + 40). Plain words,
no headings, no quotation of long stretches of the original. Some passages come from scanned
books and contain scanning errors; read through them, and don't mention them unless the text is
too garbled to understand, in which case say so in plain_english and leave use_today empty."""


class Reading(BaseModel):
    plain_english: str = Field(description="What the passage says, in modern English")
    use_today: str = Field(description="How it could be used today")


def all_cards():
    for f in sorted(CARDS.glob("*.json")):
        d = json.loads(f.read_text())
        for c in d["cards"]:
            yield {**d["meta"], **c}


def looks_garbled(text: str) -> bool:
    w = text.split()
    odd = sum(1 for x in w if re.search(r"[^\w.,;:!?'\"’‘“”()\-—]", x))
    return not w or odd / len(w) > 0.08


def pick_sample(n=50, seed=7):
    cat = json.loads((ROOT / "app" / "data" / "catalog.json").read_text())
    coll = {w["id"]: w["collections"] for w in cat["works"]}
    ocr = {w["id"] for w in cat["works"] if w["rights"].get("ocr")}
    pools = {"stoics": [], "history": [], "harvard": [], "harvard_ocr": []}
    for c in all_cards():
        if c["words"] < 60 or looks_garbled(c["text"]):
            continue
        cs = coll.get(c["work_id"], [])
        key = "stoics" if "stoics" in cs else "history" if "history" in cs else "harvard_ocr" if c["work_id"] in ocr else "harvard"
        pools[key].append(c)
    rnd = random.Random(seed)
    want = {"stoics": 20, "history": 12, "harvard": 6, "harvard_ocr": 12}
    out = []
    for k, m in want.items():
        # at most 2 cards per work so the sample covers many books
        rnd.shuffle(pools[k]); per = {}
        for c in pools[k]:
            if per.get(c["work_id"], 0) < (3 if k == "stoics" else 2) and len([x for x in out if x["_pool"] == k]) < m:
                per[c["work_id"]] = per.get(c["work_id"], 0) + 1
                out.append({**c, "_pool": k})
    return out[:n]


def user_message(c: dict) -> str:
    tr = c.get("translator") or ""
    tr = "" if re.match(r"(none|as printed)", tr, re.I) else f", translated by {tr}"
    return f"{c['author']}, {c['work']}{tr}. {c.get('loc') or ''}\n\n{c['text']}"


def summarize(client, model: str, c: dict):
    label, pin, pout, extra = MODELS[model]
    resp = client.messages.parse(model=model, max_tokens=2000, system=SYSTEM,
                                 messages=[{"role": "user", "content": user_message(c)}],
                                 output_format=Reading, **extra)
    if resp.stop_reason == "refusal":
        return None, resp.usage, "refusal"
    r = resp.parsed_output
    words = len((r.plain_english + " " + r.use_today).split())
    return {"plain_english": r.plain_english.strip(), "use_today": r.use_today.strip(), "words": words}, resp.usage, None


def make_client() -> anthropic.Anthropic:
    key = os.environ.get("COMMONPLACE_API_KEY", "").strip()
    if not key.startswith("sk-ant-"):
        sys.exit("No API key found. Add an environment variable COMMONPLACE_API_KEY (your key, starting sk-ant-) "
                 "to the 'commonplace' cloud environment, then start a NEW session. Nothing was sent or written.")
    client = anthropic.Anthropic(api_key=key)
    try:   # one cheap check before 150 calls: is the key accepted?
        client.models.retrieve("claude-haiku-5-5")
    except anthropic.AuthenticationError:
        sys.exit("The key was rejected (401). Check it was copied in full, and that the Anthropic account has "
                 "credits. Nothing was sent or written.")
    return client


def sample():
    client = make_client()
    cards = pick_sample()
    OUT.mkdir(parents=True, exist_ok=True)
    out_f = OUT / "sample.json"
    data = json.loads(out_f.read_text()) if out_f.exists() else {"cards": {}, "usage": {}}
    usage = {m: {"in": 0, "out": 0, "n": 0} for m in MODELS}
    for i, c in enumerate(cards, 1):
        entry = data["cards"].setdefault(c["id"], {"work": c["work"], "author": c["author"], "pool": c["_pool"], "summaries": {}})
        for m in MODELS:
            if m in entry["summaries"]:
                continue
            try:
                s, u, err = summarize(client, m, c)
            except anthropic.RateLimitError as e:
                print("rate limited; waiting 30s"); time.sleep(30); s, u, err = summarize(client, m, c)
            except anthropic.APIStatusError as e:
                print(f"  {m} {c['id']}: API error {e.status_code}: {e.message}"); continue
            usage[m]["in"] += u.input_tokens; usage[m]["out"] += u.output_tokens; usage[m]["n"] += 1
            entry["summaries"][m] = s or {"error": err}
        print(f"{i}/{len(cards)} {c['id']}", flush=True)
        out_f.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    # cost: measured on the sample, projected to the whole library at batch (50%) prices
    total_cards = sum(1 for _ in all_cards())
    report = {}
    for m, u in usage.items():
        if not u["n"]:
            continue
        label, pin, pout, _ = MODELS[m]
        cost = u["in"] / 1e6 * pin + u["out"] / 1e6 * pout
        per = cost / u["n"]
        report[m] = {"label": label, "cards": u["n"], "in_tokens": u["in"], "out_tokens": u["out"],
                     "sample_cost_usd": round(cost, 4),
                     "full_library_standard_usd": round(per * total_cards, 2),
                     "full_library_batch_usd": round(per * total_cards / 2, 2)}
        print(f"{label}: sample ${cost:.3f} | avg {u['in']/u['n']:.0f} in / {u['out']/u['n']:.0f} out tokens | "
              f"full library ≈ ${per*total_cards:.0f} standard, ≈ ${per*total_cards/2:.0f} with the batch discount")
    data["usage"] = report
    data["models"] = {m: v[0] for m, v in MODELS.items()}
    out_f.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    lens = [s["words"] for e in data["cards"].values() for s in e["summaries"].values() if "words" in s]
    if lens:
        print(f"summary length: max {max(lens)} words, over 100: {sum(l > 100 for l in lens)}")


if __name__ == "__main__":
    if "--sample" in sys.argv:
        sample()
    elif "--pick" in sys.argv:
        for c in pick_sample():
            print(c["_pool"], c["id"], c["words"])
    else:
        print(__doc__)
