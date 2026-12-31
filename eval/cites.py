"""Score the citation check on SciFact (https://github.com/allenai/scifact, CC BY-NC, download it yourself).

    python eval/cites.py excerpts --data DIR                   # no model calls
    python eval/cites.py judge --data DIR --n 20 --out r.jsonl # 3*n claude calls (haiku by default)

"dev" uses claims_dev.jsonl; "holdout" uses claims_train.jsonl, which nothing here was trained or tuned on.
--extra adds hand-written overstatements (eval/partly.jsonl), the case SciFact has no label for.
--app points at another copy of the package, to compare before and after a change.

Limits: SciFact claims are cleaner than real citing sentences and its sources are abstracts.
"""
import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(data, split):
    data = Path(data)
    corpus = {d["doc_id"]: d for d in map(json.loads, open(data / "corpus.jsonl"))}
    name = "claims_dev.jsonl" if split == "dev" else "claims_train.jsonl"
    return corpus, [json.loads(line) for line in open(data / name)]


def pairs(claims, n, seed):
    """n claims per label, one cited document each: (label, claim, doc_id, evidence sentence numbers)."""
    by = defaultdict(list)
    for c in claims:
        doc = c["cited_doc_ids"][0]
        found = c["evidence"].get(str(doc), [])
        label = {"SUPPORT": "supported", "CONTRADICT": "contradicted"}[found[0]["label"]] if found else "no_evidence"
        by[label].append((label, c["claim"], doc, [i for e in found for i in e["sentences"]]))
    rng = random.Random(seed)
    return [p for label in sorted(by) for p in rng.sample(by[label], min(n, len(by[label])))]


def excerpts(args):
    """Bury each cited abstract in a long document; is all the evidence still in what the judge would read?"""
    from citeplumb.cites.judge import select_passages
    corpus, claims = load(args.data, args.split)
    rng = random.Random(args.seed)
    docs = list(corpus.values())
    kept = total = 0
    for label, claim, doc_id, evidence in pairs(claims, 10_000, args.seed):
        if not evidence:
            continue
        filler, size = [], 0
        while size < args.length:
            d = rng.choice(docs)
            if d["doc_id"] != doc_id:
                filler.append(" ".join(d["abstract"]))
                size += len(filler[-1])
        filler.insert(rng.randrange(len(filler) + 1), " ".join(corpus[doc_id]["abstract"]))
        excerpt, _ = select_passages(claim, "\n".join(filler))
        kept += all(corpus[doc_id]["abstract"][i].strip() in excerpt for i in evidence)
        total += 1
    print(f"evidence kept in full: {kept}/{total} ({kept / total:.1%}), documents of about {args.length:,} characters")


def judge(args):
    from citeplumb.cites.judge import ClaudeJudge, _parse_reply
    from citeplumb.cites.sources import Source
    corpus, claims = load(args.data, args.split)
    cases = pairs(claims, args.n, args.seed)
    if args.extra:
        cases += [("overstated", r["claim"], r["doc_id"], []) for r in map(json.loads, open(HERE / "partly.jsonl"))
                  if r["split"] == args.split]

    def one(case):
        label, claim, doc_id, _ = case
        doc = corpus[doc_id]
        j = ClaudeJudge(model=args.model)
        if args.memory:     # without the tool: no source text, only what the model remembers of the title
            reply, _ = j.ask(f'Does the paper titled "{doc["title"]}" support this sentence that cites it?\n'
                             f'Sentence: {claim}\nAnswer from what you know. Reply with only JSON: '
                             '{"verdict": "supported" | "partly" | "not_supported" | "couldnt_check", "reason": "..."}')
            found = _parse_reply(reply) or {}
            said = str(found.get("verdict", "couldnt_check"))
            said = said if said in ("supported", "partly", "not_supported") else "couldnt_check"
            return {"label": label, "claim": claim, "doc_id": doc_id, "verdict": said, "said": said,
                    "reason": str(found.get("reason", "")), "cost": j.cost_usd}
        verdict = j.judge(f"{claim.rstrip('.')} [src].", "src", doc["title"],
                          Source(" ".join(doc["abstract"]), "abstract"))
        return {"label": label, "claim": claim, "doc_id": doc_id, "verdict": verdict.verdict,
                "said": verdict.model_verdict, "reason": verdict.reason, "cost": j.cost_usd}

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(one, cases))
    Path(args.out).write_text("".join(json.dumps(r) + "\n" for r in rows))
    summarise(rows)


def summarise(rows):
    columns = ["supported", "partly", "not_supported", "couldnt_check"]
    print(f"{'truth':14}{'n':>4}" + "".join(f"{c:>15}" for c in columns))
    for label in sorted({r["label"] for r in rows}):
        got = Counter(r["verdict"] for r in rows if r["label"] == label)
        print(f"{label:14}{sum(got.values()):4}" + "".join(f"{got[c]:15}" for c in columns))
    bad = [r for r in rows if r["label"] != "supported"]
    good = [r for r in rows if r["label"] == "supported"]
    print(f"bad citations passed as supported: {sum(r['verdict'] == 'supported' for r in bad)}/{len(bad)}")
    print(f"good citations flagged: {sum(r['verdict'] in ('partly', 'not_supported') for r in good)}/{len(good)}")
    print(f"couldn't check: {sum(r['verdict'] == 'couldnt_check' for r in rows)}/{len(rows)}")
    print(f"reported cost: ${sum(r['cost'] for r in rows):.4f} for {len(rows)} judgements")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("excerpts", "judge"))
    p.add_argument("--data", required=True, help="SciFact data folder")
    p.add_argument("--split", choices=("dev", "holdout"), default="dev")
    p.add_argument("--app", default=str(HERE.parent), help="folder holding the citeplumb package to test")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--n", type=int, default=20, help="claims per label")
    p.add_argument("--extra", action="store_true", help="add the hand-written overstatements")
    p.add_argument("--model", default="haiku")
    p.add_argument("--memory", action="store_true", help="ask without giving the source, to compare")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--length", type=int, default=150_000)
    p.add_argument("--out", default="cites-eval.jsonl")
    args = p.parse_args()
    sys.path.insert(0, args.app)
    {"excerpts": excerpts, "judge": judge}[args.what](args)


if __name__ == "__main__":
    main()
