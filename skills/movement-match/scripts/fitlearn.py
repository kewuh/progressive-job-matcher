#!/usr/bin/env python3
"""Movement Match fit learner (pure Python, no dependencies).

Learns how the user corrects Movement Match's fit scores, and how their real
applications went, and predicts a correction ("delta") for every job.

  final fit = clip(fitBase + delta)      unless the user set fitUser themself
                                         (then final fit = fitUser)

Training examples (target = how many points the user would move the score):
  * explicit: jobs where the user moved the score (dashboard arrows or sheet Fit edit):
        y = fitUser - fitBase                                       weight 1.0
  * implicit: the user's own status moves (no explicit edit on that job):
        shortlist +6 (0.4)  applied +8 (0.5)  interview +12 (0.8)
        offer +15 (1.0)     passed -10 (0.5)  (auto-archived jobs are ignored)
  * outcomes from learning.outcomes (real applications found in Gmail):
        interviewed / not_selected_after_interview +10 (0.8)
        offer +15 (1.0)   rejected_no_interview -8 (0.8)

Model: sparse ridge regression on hand-made features (seniority level, role
family, location, org size, org name, source, salary band, title words),
fitted by gradient descent. The prediction is shrunk while there is little data
(confidence = n_eff / (n_eff + 8)) and capped at +/-15 points.

Usage:
  python3 fitlearn.py train   --jobs-dir DIR --learning learning.json [--profile profile.json] --out model.json
  python3 fitlearn.py predict --jobs-dir DIR --model model.json [--profile profile.json] --out preds.json

--profile (the dashboard's profile doc) lets location features use the user's own
places (profile.places or profile.locationFilters). Pass the same file to both.
"""
import argparse, glob, json, math, os, re, time

VERSION = 1
CAP = 15.0
STOP = set("a an and the of for to in at on with &amp; & - – — / , . ( ) senior sr jr".split())

LEVELS = [
    ("chief", r"\bchief\b|\bc[eo]o\b|executive director"),
    ("vp", r"\bvp\b|vice president|\bsvp\b|\bevp\b"),
    ("head", r"\bhead of\b|\bhead\b"),
    ("director", r"\bdirector\b"),
    ("lead", r"\blead\b|\bprincipal\b"),
    ("manager", r"\bmanager\b"),
    ("strategist", r"\bstrategist\b|\badvis[eo]r\b|\bconsultant\b"),
    ("organizer", r"\borgani[sz]er\b|\bcampaigner\b|\borganising\b"),
    ("officer", r"\bofficer\b|\bexecutive\b"),
    ("specialist", r"\bspecialist\b|\bproducer\b|\beditor\b"),
    ("associate", r"\bassociate\b|\banalyst\b"),
    ("coordinator", r"\bcoordinator\b|\bassistant\b"),
]
FAMILIES = [
    ("digital", r"digital|online|web|tech"),
    ("campaigns", r"campaign"),
    ("organizing", r"organi[sz]|mobili[sz]|field|power|volunteer"),
    ("fundraising", r"fundrais|donor|giving|development|philanthrop|revenue|sustainer|loyalty|major gift|advancement"),
    ("comms", r"communicat|press|media relations|public affairs|spokes"),
    ("content", r"content|social|editorial|video|creative|writer|storytell|audience"),
    ("email_sms", r"email|sms|text|crm|list"),
    ("ads", r"\bads\b|paid|advertis|acquisition|performance"),
    ("data", r"data|analyt|insight|research|polling|experiment"),
    ("growth", r"growth|marketing|lifecycle|product"),
    ("policy", r"policy|advocacy|legislat|government affairs|political"),
    ("engagement", r"engag|member|community|supporter|constituen"),
    ("operations", r"operation|program manager|project|partnership"),
]
BIG_ORGS = [
    "aclu", "amnesty", "southern poverty law center", "splc", "earthjustice", "sierra club",
    "planned parenthood", "ford foundation", "doctors without borders", "msf", "unicef",
    "international rescue committee", "nyu", "human rights watch", "nrdc",
    "natural resources defense council", "environmental defense fund", "greenpeace",
    "brennan center", "npr", "openai", "anthropic", "google", "meta", "oxfam", "save the children",
    "red cross", "world wildlife fund", "wwf", "nature conservancy", "american heart association",
    "college board", "nspcc", "british heart foundation", "cancer research uk", "macmillan",
    "rockefeller", "gates foundation", "open society", "national ms society",
    "national multiple sclerosis society", "conservation international", "the one campaign",
]
SMALL_HINTS = r"agency|collective|union|alliance|project|network|lab\b|labs\b|action|movement|coalition|campaign"


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-z0-9& ]+", " ", s)
    s = re.sub(r"^the ", "", s.strip())
    s = re.sub(r"\b(inc|llc|ltd|foundation|fund|usa|us|uk)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def level_of(title):
    t = (title or "").lower()
    lv = "other"
    for name, rx in LEVELS:
        if re.search(rx, t):
            lv = name
            break
    if lv in ("director", "manager") and re.search(r"\b(senior|sr\.?)\b", t):
        lv = "senior_" + lv
    if lv == "director" and re.search(r"\b(deputy|associate|assistant)\b", t):
        lv = "deputy_director"
    return lv


PLACES = []  # filled from --profile: [(key, compiled regex or None, [terms])]


def load_places(path):
    """Read the user's places from their profile doc (places[] or locationFilters[])."""
    global PLACES
    PLACES = []
    if not path or not os.path.exists(path):
        return
    p = json.load(open(path))
    p = p.get("data", p)
    for i, x in enumerate(p.get("places") or []):
        PLACES.append((x.get("key") or "p%d" % i, None, [str(t).lower() for t in x.get("match") or []]))
    if not PLACES:
        for i, x in enumerate(p.get("locationFilters") or []):
            try:
                PLACES.append(("f%d" % i, re.compile(x.get("match") or "^$", re.I), []))
            except re.error:
                pass


def _term_in(t, l):
    if len(t) <= 3:
        return re.search(r"(^|[^a-z])" + re.escape(t) + r"([^a-z]|$)", l) is not None
    return t in l


def loc_of(loc):
    l = (loc or "").lower()
    if not l.strip():
        return "unknown"
    if re.search(r"remote|anywhere|work from home", l):
        return "remote"
    for key, rx, terms in PLACES:
        if (rx and rx.search(l)) or any(_term_in(t, l) for t in terms):
            return key
    first = re.split(r"[,(;/]", l)[0].strip()
    return re.sub(r"[^a-z0-9]+", "_", first)[:30] or "other"


def salary_band(s):
    nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]{2,}", s or "")]
    nums = [n for n in nums if n >= 1000]
    if not nums:
        return "none"
    v = max(nums)
    if "£" in (s or ""):
        v *= 1.25
    if v < 70000:
        return "lt70k"
    if v < 100000:
        return "70_100k"
    if v < 140000:
        return "100_140k"
    return "140k_plus"


def org_size(org, org_type=""):
    o = norm(org)
    ot = (org_type or "").lower()
    if "large" in ot or "national institution" in ot:
        return "big"
    if "small" in ot or "agency" in ot:
        return "small"
    if any(b in o for b in BIG_ORGS):
        return "big"
    if re.search(SMALL_HINTS, o):
        return "small_hint"
    return "unknown"


def source_of(src):
    """A short, stable label for where a job came from (e.g. "linkedin", "org_watch", "idealist")."""
    s = (src or "").lower()
    for k in ["linkedin", "bluesky", "org watch", "gmail", "hiring", "web search", "sheet"]:
        if k in s:
            return re.sub(r"[^a-z0-9]+", "_", k)
    s = re.sub(r"^(watchlist|email|search)\s*:\s*", "", s)
    s = re.sub(r"\(.*?\)", "", s)
    words = re.findall(r"[a-z0-9]+", s)[:3]
    return "_".join(words) or "other"


def features(job, org_type=""):
    title = job.get("title", "")
    f = {"bias": 1.0}
    lv = level_of(title)
    f["lvl:" + lv] = 1.0
    t = title.lower()
    fams = [n for n, rx in FAMILIES if re.search(rx, t)]
    for n in fams or ["none"]:
        f["fam:" + n] = 1.0 / math.sqrt(max(1, len(fams)))
    loc = loc_of(job.get("location", ""))
    f["loc:" + loc] = 1.0
    size = org_size(job.get("org", ""), org_type or job.get("orgType", ""))
    f["size:" + size] = 1.0
    f["size_lvl:%s|%s" % (size, lv)] = 1.0
    on = norm(job.get("org", ""))
    if on:
        f["org:" + on] = 1.0
    f["src:" + source_of(job.get("source", ""))] = 0.5
    f["sal:" + salary_band(job.get("salary", ""))] = 0.5
    words = [w for w in re.findall(r"[a-z]+", t) if w not in STOP and len(w) > 2]
    for w in set(words):
        f["w:" + w] = 0.4
    return f


def load_jobs(d):
    out = []
    for p in glob.glob(os.path.join(d, "*.json")):
        try:
            j = json.load(open(p))
        except Exception:
            continue
        j.setdefault("id", os.path.basename(p)[:-5])
        out.append(j)
    return out


def base_fit(j):
    b = j.get("fitBase")
    return float(b if b is not None else (j.get("fit") or 0))


IMPLICIT = {"shortlist": (6, .4), "applied": (8, .5), "interview": (12, .8), "offer": (15, 1.0), "passed": (-10, .5)}
OUTCOME = {"interviewed": (10, .8), "not_selected_after_interview": (10, .8), "offer": (15, 1.0),
           "rejected_no_interview": (-8, .8), "applied": (3, .2), "shortlisted": (3, .2), "passed": (-6, .4)}


def examples(jobs, learning):
    ex = []
    seen_keys = set()
    for j in jobs:
        key = (norm(j.get("org")), norm(j.get("title")))
        if j.get("fitUser") is not None:
            ex.append((features(j), float(j["fitUser"]) - base_fit(j), 1.0, "explicit"))
            seen_keys.add(key)
            continue
        st = j.get("status")
        if st in IMPLICIT and "auto-archived" not in (j.get("notes") or ""):
            if st == "passed" and not j.get("movedAt"):
                continue
            y, w = IMPLICIT[st]
            ex.append((features(j), y, w, "implicit"))
            seen_keys.add(key)
    for o in (learning or {}).get("outcomes", []):
        stage = o.get("stage")
        if stage not in OUTCOME:
            continue
        key = (norm(o.get("org")), norm(o.get("title")))
        if key in seen_keys and stage in ("applied", "shortlisted", "passed"):
            continue
        y, w = OUTCOME[stage]
        pseudo = {"title": o.get("title", ""), "org": o.get("org", ""), "location": o.get("location", ""),
                  "source": "gmail"}
        ex.append((features(pseudo, o.get("orgType", "")), y, w, "outcome"))
    return ex


def train(ex, lam=2.0, epochs=1500, lr=0.5):
    """Ridge regression (sum_i wt_i*(pred_i-y_i)^2 + lam*|w|^2) fitted with full-batch Adagrad."""
    w, acc = {}, {}
    if not ex:
        return w
    n = sum(e[2] for e in ex)
    for ep in range(epochs):
        grad = {}
        for f, y, wt, _ in ex:
            err = (sum(w.get(k, 0.0) * v for k, v in f.items()) - y) * wt
            for k, v in f.items():
                grad[k] = grad.get(k, 0.0) + err * v
        for k, g in grad.items():
            g = (g + lam * w.get(k, 0.0)) / n
            acc[k] = acc.get(k, 0.0) + g * g
            w[k] = w.get(k, 0.0) - lr * g / (math.sqrt(acc[k]) + 1e-8)
    return {k: round(v, 4) for k, v in w.items() if abs(v) >= 0.02}


def pretty(k):
    kind, _, val = k.partition(":")
    val = val.replace("_", " ")
    return {"lvl": "level: " + val, "fam": "role type: " + val, "loc": "location: " + val,
            "size": "org size: " + val.replace("small hint", "small-sounding org"),
            "size_lvl": "org size × level: " + val.replace("|", " × "), "org": "organisation: " + val,
            "src": "source: " + val, "sal": "salary: " + val, "w": "title word “%s”" % val,
            "bias": "overall"}.get(kind, k)


def cmd_train(a):
    jobs = load_jobs(a.jobs_dir)
    learning = json.load(open(a.learning)) if a.learning and os.path.exists(a.learning) else {}
    ex = examples(jobs, learning)
    w = train(ex)
    n_eff = sum(e[2] for e in ex)
    counts = {}
    for e in ex:
        counts[e[3]] = counts.get(e[3], 0) + 1
    ranked = sorted(((k, v) for k, v in w.items() if k != "bias"), key=lambda kv: -abs(kv[1]))
    model = {
        "version": VERSION, "trainedAt": int(time.time() * 1000), "nExamples": len(ex),
        "nEffective": round(n_eff, 2), "counts": counts, "confidence": round(n_eff / (n_eff + 8), 3),
        "cap": CAP, "weights": dict(ranked[:400] + ([("bias", w["bias"])] if "bias" in w else [])),
        "topUp": [{"feature": pretty(k), "points": round(v, 1)} for k, v in ranked if v > 0][:8],
        "topDown": [{"feature": pretty(k), "points": round(v, 1)} for k, v in ranked if v < 0][:8],
    }
    json.dump(model, open(a.out, "w"), indent=1)
    print(json.dumps({k: model[k] for k in ("nExamples", "nEffective", "counts", "confidence", "topUp", "topDown")}, indent=1))


def cmd_predict(a):
    model = json.load(open(a.model))
    w, conf, cap = model.get("weights", {}), model.get("confidence", 0), model.get("cap", CAP)
    out = {}
    for j in load_jobs(a.jobs_dir):
        f = features(j)
        contrib = sorted(((k, w.get(k, 0) * v) for k, v in f.items() if w.get(k)), key=lambda kv: -abs(kv[1]))
        raw = sum(c for _, c in contrib)
        delta = max(-cap, min(cap, raw * conf))
        base = base_fit(j)
        final = j["fitUser"] if j.get("fitUser") is not None else max(0, min(100, round(base + delta)))
        sgn = 1 if delta >= 0 else -1
        reasons = [("%s %+.1f" % (pretty(k), c * conf)) for k, c in contrib if k != "bias" and c * sgn > 0 and abs(c * conf) >= 0.15][:3] if abs(delta) >= 0.5 else []
        out[j["id"]] = {"fitBase": base, "delta": round(delta, 1), "fit": int(final), "reasons": reasons}
    json.dump(out, open(a.out, "w"), indent=1)
    ch = sum(1 for v in out.values() if abs(v["delta"]) >= 1)
    print("predicted %d jobs; %d moved by 1+ points" % (len(out), ch))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train"); t.add_argument("--jobs-dir", required=True); t.add_argument("--learning"); t.add_argument("--profile"); t.add_argument("--out", required=True)
    p = sp.add_parser("predict"); p.add_argument("--jobs-dir", required=True); p.add_argument("--model", required=True); p.add_argument("--profile"); p.add_argument("--out", required=True)
    a = ap.parse_args()
    load_places(a.profile)
    cmd_train(a) if a.cmd == "train" else cmd_predict(a)
