"""Retrain the MindTrack text model on the full 'Sentiment Analysis for Mental Health' dataset.

Usage:
    python train_model.py path/to/Combined_Data.csv [--xgb] [--out model_new]

What it does (and why):
  * keeps the 4 classes the website uses: Normal, Anxiety, Depression, Suicidal
  * removes empty texts and DUPLICATES (duplicates leak between train and test and inflate scores)
  * does NOT use text-length features (in this dataset 'Normal' posts are very short, so length
    lets a model cheat; the old FYP 1 model learned exactly that shortcut)
  * stratified 80/10/10 train / validation / test split, fixed seed
  * compares models on the validation set, reports the final test set ONCE
  * reports accuracy, macro-F1, per-class precision/recall, confusion matrix,
    results by text length, and the trade-off for the crisis (Suicidal) threshold
"""
import argparse
import json
import os
import pickle
import re
import time
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd
from nltk.stem import PorterStemmer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import train_test_split
from sklearn.naive_bayes import ComplementNB
from sklearn.preprocessing import LabelEncoder
from sklearn.svm import LinearSVC

warnings.filterwarnings("ignore")
CLASSES = ["Normal", "Anxiety", "Depression", "Suicidal"]
SEED = 42
_stem = PorterStemmer()


@lru_cache(maxsize=None)
def stem_word(w):
    return _stem.stem(w)


def clean_and_stem(text: str) -> str:
    """Must stay identical to nlp.clean_and_stem used by the website."""
    text = text.lower()
    text = re.sub(r"http[s]?://\S+", "", text)
    text = re.sub(r"\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"@\w+", "", text)
    text = re.sub(r"[^\w\s]", "", text)
    return " ".join(stem_word(t) for t in re.findall(r"\w+", text))


def load(path):
    df = pd.read_csv(path)
    df = df[["statement", "status"]].dropna()
    df["statement"] = df["statement"].astype(str).str.strip()
    df = df[df["status"].isin(CLASSES) & (df["statement"].str.len() > 0)]
    n0 = len(df)
    # drop texts that appear with conflicting labels, then exact duplicates
    conflict = df.groupby("statement")["status"].nunique()
    df = df[~df["statement"].isin(conflict[conflict > 1].index)]
    df = df.drop_duplicates("statement")
    df["statement"] = df["statement"].str.slice(0, 5000)
    print(f"rows in 4 classes: {n0} -> after removing duplicates/conflicts: {len(df)}")
    return df.reset_index(drop=True)


def evaluate(y_true, y_pred, names):
    rep = classification_report(y_true, y_pred, target_names=names, output_dict=True, zero_division=0)
    return {"accuracy": accuracy_score(y_true, y_pred), "macro_f1": f1_score(y_true, y_pred, average="macro"),
            "per_class": {n: {k: rep[n][k] for k in ("precision", "recall", "f1-score", "support")} for n in names}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--xgb", action="store_true", help="also train XGBoost (slow)")
    ap.add_argument("--out", default="model_new")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    df = load(args.csv)
    print(df["status"].value_counts().to_string())
    t0 = time.time()
    df["clean"] = [clean_and_stem(t) for t in df["statement"]]
    df["words"] = df["statement"].str.split().str.len()
    print(f"cleaning+stemming done in {time.time() - t0:.0f}s")

    enc = LabelEncoder().fit(CLASSES)
    y = enc.transform(df["status"])
    idx = np.arange(len(df))
    tr, rest = train_test_split(idx, test_size=0.2, stratify=y, random_state=SEED)
    va, te = train_test_split(rest, test_size=0.5, stratify=y[rest], random_state=SEED)
    print(f"train {len(tr)} | validation {len(va)} | test {len(te)}")

    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=3, max_df=0.9, sublinear_tf=True, max_features=200000)
    Xtr = vec.fit_transform(df["clean"].iloc[tr])
    Xva, Xte = vec.transform(df["clean"].iloc[va]), vec.transform(df["clean"].iloc[te])
    names = list(enc.classes_)

    models = {
        "Complement Naive Bayes": ComplementNB(alpha=0.3),
        "Logistic Regression (C=10)": LogisticRegression(C=10, max_iter=300, class_weight="balanced", solver="saga" if False else "lbfgs", n_jobs=2),
        "Logistic Regression (C=3)": LogisticRegression(C=3, max_iter=300, class_weight="balanced", n_jobs=2),
        "Linear SVM (C=0.5)": LinearSVC(C=0.5, class_weight="balanced"),
    }
    if args.xgb:
        from sklearn.feature_selection import SelectKBest, chi2
        from sklearn.pipeline import make_pipeline
        from xgboost import XGBClassifier
        models["XGBoost (20k chi2 features)"] = make_pipeline(
            SelectKBest(chi2, k=20000),
            XGBClassifier(n_estimators=200, max_depth=6, learning_rate=0.15, tree_method="hist", n_jobs=2, random_state=SEED))

    rows, fitted = [], {}
    for name, m in models.items():
        t0 = time.time()
        m.fit(Xtr, y[tr])
        secs = time.time() - t0
        ev = evaluate(y[va], m.predict(Xva), names)
        fitted[name] = m
        rows.append({"model": name, "val_accuracy": round(ev["accuracy"], 4), "val_macro_f1": round(ev["macro_f1"], 4),
                     "val_suicidal_recall": round(ev["per_class"]["Suicidal"]["recall"], 4), "train_seconds": round(secs)})
        print(rows[-1])
    table = pd.DataFrame(rows)
    table.to_csv(os.path.join(args.out, "model_comparison_validation.csv"), index=False)

    # choose best model that can output probabilities (needed for confidence and crisis threshold)
    prob_ok = [r for r in rows if "SVM" not in r["model"]]
    best_name = max(prob_ok, key=lambda r: r["val_macro_f1"])["model"]
    best = fitted[best_name]
    print("selected:", best_name)

    # ---- final test evaluation (once) ----
    pred = best.predict(Xte)
    ev = evaluate(y[te], pred, names)
    print(classification_report(y[te], pred, target_names=names, digits=3))
    cm = confusion_matrix(y[te], pred)

    # all models on test, for the report table
    test_rows = []
    for name, m in fitted.items():
        e = evaluate(y[te], m.predict(Xte), names)
        test_rows.append({"model": name, "test_accuracy": round(e["accuracy"], 4), "test_macro_f1": round(e["macro_f1"], 4),
                          "test_suicidal_recall": round(e["per_class"]["Suicidal"]["recall"], 4)})
    pd.DataFrame(test_rows).to_csv(os.path.join(args.out, "model_comparison_test.csv"), index=False)

    # results by text length (short texts are where the old model failed)
    words = df["words"].iloc[te].values
    buckets = [("1-7 words", 1, 7), ("8-19 words", 8, 19), ("20-59 words", 20, 59), ("60+ words", 60, 10**9)]
    by_len = []
    for lab, lo, hi in buckets:
        mk = (words >= lo) & (words <= hi)
        if mk.sum() == 0:
            continue
        yt, yp = y[te][mk], pred[mk]
        sub = {"bucket": lab, "n": int(mk.sum()), "accuracy": round(accuracy_score(yt, yp), 4),
               "macro_f1": round(f1_score(yt, yp, average="macro"), 4)}
        s = enc.transform(["Suicidal"])[0]
        sub["suicidal_recall"] = round(float(((yp == s) & (yt == s)).sum() / max((yt == s).sum(), 1)), 4)
        sub["class_mix"] = {n: int((yt == i).sum()) for i, n in enumerate(names)}
        by_len.append(sub)
    print(json.dumps(by_len, indent=1))

    # crisis threshold trade-off on P(Suicidal)
    thr = []
    if hasattr(best, "predict_proba"):
        P = best.predict_proba(Xte)
        s = enc.transform(["Suicidal"])[0]
        is_s = y[te] == s
        for t in (0.15, 0.2, 0.25, 0.3, 0.4, 0.5):
            flag = P[:, s] >= t
            thr.append({"threshold": t, "suicidal_recall": round(float(flag[is_s].mean()), 4),
                        "false_alarm_rate_on_others": round(float(flag[~is_s].mean()), 4)})
        print(pd.DataFrame(thr).to_string(index=False))

    # confusion-matrix picture
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5.2, 4.4))
        ax.imshow(cm, cmap="Greens")
        ax.set_xticks(range(4)); ax.set_yticks(range(4)); ax.set_xticklabels(names, rotation=30); ax.set_yticklabels(names)
        for i in range(4):
            for j in range(4):
                ax.text(j, i, cm[i, j], ha="center", va="center", color="white" if cm[i, j] > cm.max() / 2 else "black")
        ax.set_xlabel("Predicted"); ax.set_ylabel("Actual"); ax.set_title("Confusion matrix (test set)")
        fig.tight_layout(); fig.savefig(os.path.join(args.out, "confusion_matrix.png"), dpi=160)
    except Exception as e:  # plotting is optional
        print("plot skipped:", e)

    metrics = {"selected_model": best_name, "n_train": len(tr), "n_val": len(va), "n_test": len(te),
               "test": ev, "confusion_matrix": cm.tolist(), "classes": names, "by_text_length": by_len,
               "crisis_threshold_tradeoff": thr}
    with open(os.path.join(args.out, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)
    for fname, obj in (("model.pkl", best), ("vectorizer.pkl", vec), ("label_encoder.pkl", enc)):
        with open(os.path.join(args.out, fname), "wb") as f:
            pickle.dump(obj, f)
    print("saved to", args.out)


if __name__ == "__main__":
    main()
