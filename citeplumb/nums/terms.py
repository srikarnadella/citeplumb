"""Names: how column headers, keys and prose words are normalised and compared."""
import re
from functools import lru_cache

FIELD_ALIASES = {
    "method": "method", "model": "method", "system": "method", "approach": "method",
    "algorithm": "method", "variant": "method", "classifier": "method", "estimator": "method",
    "regressor": "method", "forecaster": "method", "clusterer": "method", "detector": "method",
    "dataset": "dataset", "data": "dataset", "task": "dataset", "benchmark": "dataset",
    "split": "split", "subset": "split",
}
SPLITS = {"train": "train", "training": "train", "val": "val", "valid": "val",
          "validation": "val", "dev": "val", "test": "test"}
# canonical metric -> spellings
METRICS = {
    "accuracy": ["accuracy", "acc", "top1", "top-1"],
    "f1": ["f1", "f1 score", "f-1", "f1score", "macro f1"],
    "precision": ["precision"],
    "recall": ["recall"],
    "auroc": ["auroc", "auc", "roc auc", "rocauc"],
    "loss": ["loss"],
    "bleu": ["bleu"],
    "rouge": ["rouge"],
    "latency": ["latency", "latency ms", "inference time"],
    "throughput": ["throughput"],
    "error": ["error", "error rate"],
    "rmse": ["rmse"],
    "mae": ["mae"],
    "perplexity": ["perplexity", "ppl"],
    "params": ["params", "parameters"],
    "memory": ["memory", "mem"],
}
# metrics where 0.84 and 84% mean the same thing
RATE_METRICS = {"accuracy", "f1", "precision", "recall", "auroc", "error", "bleu", "rouge"}
LOWER_IS_BETTER = {"error", "loss", "latency", "rmse", "mae", "perplexity", "params", "memory"}
# fields that identify repeats of one configuration (averaged over)
REPEAT_FIELDS = {"seed", "fold", "trial", "repeat"}
# how many things were counted, not a result: a caption's "over 15 seeds" must not turn every cell into one
COUNT_FIELDS = {"seeds", "nseeds", "numseeds", "runs", "nruns", "numruns", "support"}
# numeric columns that are identifiers, not results
STEP_FIELDS = {"epoch", "step", "iteration", "iter"}
ID_FIELDS = REPEAT_FIELDS | STEP_FIELDS | {"id", "run", "layer", "layers", "k"}
GENERIC_STEMS = {"results", "result", "metrics", "metric", "summary", "log", "logs", "eval",
                 "output", "outputs", "out", "train", "test", "stdout", "final", "scores"}
OURS = ["ours", "our method", "our model", "our approach", "our system", "proposed method",
        "proposed model", "proposed approach"]


@lru_cache(maxsize=100_000)      # a large results folder asks for the same few thousand names millions of times
def norm(s):
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def words(s):
    return [w for w in re.split(r"[^A-Za-z0-9]+", str(s)) if w]


_METRIC_LOOKUP = {norm(a): k for k, v in METRICS.items() for a in v}


def metric_suffix(stem):
    """'FCN_accuracy' -> ('FCN', 'accuracy'): result files are often named after what they hold."""
    m = re.fullmatch(r"(.+?)[_\-. ]+([A-Za-z0-9]+)", stem)
    metric = m and _METRIC_LOOKUP.get(norm(m[2]))
    return (m[1], metric) if metric else (stem, None)


def split_metric(name):
    """'test_acc' -> ('accuracy', 'test'). Unknown names are kept as normalised text."""
    split = None
    rest = []
    for w in words(name):
        if w.lower() in SPLITS and split is None:
            split = SPLITS[w.lower()]
        else:
            rest.append(w)
    key = norm("".join(rest)) or norm(name)
    return _METRIC_LOOKUP.get(key, key), split


def field_name(name):
    n = norm(name)
    if n.endswith("name") and n[:-4] in FIELD_ALIASES:      # classifier_name, dataset_name
        n = n[:-4]
    return FIELD_ALIASES.get(n, n)


def term_pattern(text):
    """Regex matching a name loosely: 'cifar10' also matches 'CIFAR-10'."""
    parts = re.findall(r"[a-z]+|\d+", str(text).lower())
    if not parts:
        return None
    body = r"[\s\-_./]*".join(map(re.escape, parts))
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9]|\.\d)", re.I)
