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
2. use_today: how the idea could be used in everyday life today (work, family, money, health,
   leadership, dealing with setbacks). Be specific: name a real situation a person might be in
   and what they would actually do differently. Practical, not preachy. If the passage is pure
   narrative or description with no lesson, say briefly why it is still worth knowing.

Rules: together the two parts must be 250 words or fewer (aim for about 120 + 100; shorter is
fine when the passage is simple). Plain words, no headings, no quotation of long stretches of
the original. Some passages come from scanned books and contain scanning errors; read through
them, and don't mention them unless the text is too garbled to understand, in which case say so
in plain_english and leave use_today empty."""

MAX_WORDS = 250                     # hard cap for plain_english + use_today together
DEFAULT_MODEL = "claude-haiku-5-5"  # chosen after the 50-card comparison
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["plain_english", "use_today"],
          "properties": {"plain_english": {"type": "string"}, "use_today": {"type": "string"}}}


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


def words_of(s: dict) -> int:
    return len((s.get("plain_english", "") + " " + s.get("use_today", "")).split())


def shorten(client, model: str, c: dict, s: dict):
    """A summary over the cap is re-asked once with its own length stated; if still over, it is
    cut back at sentence ends (never mid-sentence). Returns (summary, usage or None)."""
    label, pin, pout, extra = MODELS[model]
    n = words_of(s)
    resp = client.messages.parse(
        model=model, max_tokens=2000, system=SYSTEM, output_format=Reading, **extra,
        messages=[{"role": "user", "content": user_message(c)},
                  {"role": "assistant", "content": json.dumps({"plain_english": s["plain_english"], "use_today": s["use_today"]})},
                  {"role": "user", "content": f"That is {n} words. Rewrite it in {MAX_WORDS - 30} words or fewer in total, keeping the most useful points."}])
    if resp.stop_reason != "refusal" and resp.parsed_output:
        r = resp.parsed_output
        s = {"plain_english": r.plain_english.strip(), "use_today": r.use_today.strip()}
    for key in ("use_today", "plain_english"):
        while words_of(s) > MAX_WORDS:
            sents = re.split(r"(?<=[.!?])\s+", s[key])
            if len(sents) <= 1:
                break
            s[key] = " ".join(sents[:-1])
    return s, resp.usage


def trim_to_cap(s: dict) -> dict:
    s = dict(s)
    for key in ("use_today", "plain_english"):
        while words_of(s) > MAX_WORDS:
            sents = re.split(r"(?<=[.!?])\s+", s[key])
            if len(sents) <= 1:
                break
            s[key] = " ".join(sents[:-1])
    if words_of(s) > MAX_WORDS:        # one very long sentence: hard cut at the cap
        w = s["use_today"].split()
        keep = max(0, MAX_WORDS - len(s["plain_english"].split()))
        s["use_today"] = " ".join(w[:keep]).rstrip(",;:") + "…"
    return s


def trial(n=50):
    """The 50-card sample again, chosen model only, with the current cap: measures length + cost."""
    client = make_client()
    model = DEFAULT_MODEL
    label, pin, pout, _ = MODELS[model]
    tin = tout = 0; lens = []; fixed = 0; out = {}
    for c in pick_sample(n):
        s, u, err = summarize(client, model, c)
        tin += u.input_tokens; tout += u.output_tokens
        if s and s["words"] > MAX_WORDS:
            s, u2 = shorten(client, model, c, s); fixed += 1
            tin += u2.input_tokens; tout += u2.output_tokens
        if s:
            lens.append(words_of(s)); out[c["id"]] = s
    total_cards = sum(1 for c in all_cards() if not looks_garbled(c["text"]))
    cost = tin / 1e6 * pin + tout / 1e6 * pout
    per = cost / n
    print(f"{label}, cap {MAX_WORDS}: {n} cards cost ${cost:.4f} | avg {tin/n:.0f} in / {tout/n:.0f} out tokens")
    print(f"length: avg {sum(lens)/len(lens):.0f} words, max {max(lens)}, re-asked for being too long: {fixed}")
    print(f"full library ({total_cards} cards): ≈ ${per*total_cards:.2f} standard, ≈ ${per*total_cards/2:.2f} with the batch discount")
    (ROOT / "cache").mkdir(exist_ok=True)
    (ROOT / "cache" / "trial.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- full library (Message Batches, 50% off)
STATE = ROOT / "cache" / "summaries_state.json"


def run_all(model: str = DEFAULT_MODEL, chunk: int = 10000, limit: int | None = None, state_path: Path | None = None):
    """Summarize every card (garbled scan cards skipped) with the Message Batches API.
    Resumable: progress is kept in cache/summaries_state.json, finished cards are never re-sent."""
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    global STATE
    if state_path:
        STATE = state_path
    STATE.parent.mkdir(parents=True, exist_ok=True)
    client = make_client()
    label, pin, pout, extra = MODELS[model]
    state = json.loads(STATE.read_text()) if STATE.exists() else {"model": model, "batches": [], "done": {}, "usage": {"in": 0, "out": 0}}
    cards = {c["id"]: c for c in all_cards() if not looks_garbled(c["text"])}
    if limit:
        cards = dict(list(cards.items())[:limit])
    # 1) collect results of batches that already finished
    collect(client, state, cards, model)
    todo = [cid for cid in cards if cid not in state["done"]]
    pending = [b for b in state["batches"] if not b.get("collected")]
    if not todo and not pending:
        if limit:   # test run: show results, don't write app files
            u = state["usage"]; cost = (u["in"] / 1e6 * pin + u["out"] / 1e6 * pout) / 2
            lens = [words_of(v) for v in state["done"].values() if v]
            print(f"TEST OK: {len(lens)} summaries, words avg {sum(lens)/max(1,len(lens)):.0f} max {max(lens or [0])}, cost ${cost:.4f}")
            return
        write_outputs(state, cards, model); return
    if pending:
        print(f"{len(pending)} batch(es) still running; {len(todo)} cards not yet sent. Run again later.")
        return
    # 2) send what's left, in chunks (custom_id can't contain ':' so the card id is mapped to an index)
    for i in range(0, len(todo), chunk):
        part = todo[i:i + chunk]
        reqs = [Request(custom_id=f"c{n}", params=MessageCreateParamsNonStreaming(
                    model=model, max_tokens=1200, system=SYSTEM,
                    messages=[{"role": "user", "content": user_message(cards[cid])}],
                    thinking=extra["thinking"],
                    output_config={**extra["output_config"], "format": {"type": "json_schema", "schema": SCHEMA}}))
                for n, cid in enumerate(part)]
        b = client.messages.batches.create(requests=reqs)
        state["batches"].append({"id": b.id, "ids": part})
        STATE.write_text(json.dumps(state))
        print(f"sent batch {b.id} with {len(part)} cards", flush=True)
    print("All batches sent. They usually finish within an hour; run this again to collect.")


def collect(client, state, cards, model):
    for b in state["batches"]:
        if b.get("collected"):
            continue
        info = client.messages.batches.retrieve(b["id"])
        if info.processing_status != "ended":
            rc = info.request_counts
            print(f"batch {b['id']}: {info.processing_status} (done {rc.succeeded + rc.errored}, processing {rc.processing})")
            continue
        over = []
        for r in client.messages.batches.results(b["id"]):
            cid = b["ids"][int(r.custom_id[1:])]
            if r.result.type != "succeeded":
                continue                       # errored / expired: left out of "done", re-sent next run
            msg = r.result.message
            state["usage"]["in"] += msg.usage.input_tokens; state["usage"]["out"] += msg.usage.output_tokens
            if msg.stop_reason == "refusal":
                state["done"][cid] = None; continue
            try:
                d = json.loads(next(x.text for x in msg.content if x.type == "text"))
                s = {"plain_english": d["plain_english"].strip(), "use_today": d["use_today"].strip()}
            except Exception:
                continue
            state["done"][cid] = s
            if words_of(s) > MAX_WORDS:
                over.append(cid)
        # anything over the cap (about 1 in 20): trimmed at the last whole sentence that fits.
        # Free and instant; re-asking ~4,000 cards one by one would take hours at full price.
        for cid in over:
            state["done"][cid] = trim_to_cap(state["done"][cid])
        b["collected"] = True
        STATE.write_text(json.dumps(state))
        print(f"collected batch {b['id']}: {len(b['ids'])} cards, {len(over)} shortened", flush=True)


def write_outputs(state, cards, model):
    """One file per work: app/data/summaries/<work>.json (the app loads it with the work's cards)."""
    label, pin, pout, _ = MODELS[model]
    by_work = {}
    for cid, s in state["done"].items():
        if s and cid in cards:
            by_work.setdefault(cards[cid]["work_id"], {})[cid] = s
    OUT.mkdir(parents=True, exist_ok=True)
    for wid, m in by_work.items():
        (OUT / f"{wid}.json").write_text(json.dumps(
            {"model": model, "model_label": label, "max_words": MAX_WORDS, "cards": m}, ensure_ascii=False, separators=(",", ":")))
    u = state["usage"]
    cost = (u["in"] / 1e6 * pin + u["out"] / 1e6 * pout) / 2      # batch price
    print(f"wrote summaries for {sum(len(m) for m in by_work.values())} cards in {len(by_work)} works; "
          f"spent ≈ ${cost:.2f}")


if __name__ == "__main__":
    if "--sample" in sys.argv:
        sample()
    elif "--trial" in sys.argv:
        trial()
    elif "--all" in sys.argv:
        run_all()
    elif "--test-batch" in sys.argv:     # 20 cards through the real batch path; run again to collect
        run_all(limit=20, state_path=ROOT / "cache" / "summaries_test_state.json")
    elif "--pick" in sys.argv:
        for c in pick_sample():
            print(c["_pool"], c["id"], c["words"])
    else:
        print(__doc__)
