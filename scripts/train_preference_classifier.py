#!/usr/bin/env python3
"""
可選：用已標註的 CSV 訓練「偏好多標籤」小型分類器，與 TF-IDF 檢索並用或取代粗規則標籤。

CSV 建議欄位（UTF-8）：
  text,tag1,tag2,...   或   text,tags   （tags 為以空白或逗號分隔的標籤）

範例列：
  "想去東京五天吃拉麵逛神社",美食,文化
  "帶爸媽大阪慢慢走",長輩,美食

用法：
  pip install scikit-learn pandas
  python scripts/train_preference_classifier.py --csv data/labeled_queries.csv --out data/preference_clf.joblib

推論時：對新 query 呼叫 model.predict_proba(vectorizer.transform([q]))，取機率高的標籤，
再與 DB 內「同標籤」列做交集篩選 + 現有的 TF-IDF 排序（混合檢索）。
此腳本僅示範訓練管線；要接進 API 需在 user_travel_db 內載入 joblib 並改 build_peer_hints_for_planning。
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", required=True, help="已標註 CSV 路徑")
    parser.add_argument("--out", default="data/preference_clf.joblib", help="輸出 joblib")
    args = parser.parse_args()

    try:
        import joblib
        import numpy as np
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.multiclass import OneVsRestClassifier
        from sklearn.preprocessing import MultiLabelBinarizer
    except ImportError as e:
        raise SystemExit(f"請先安裝：pip install scikit-learn joblib numpy pandas  ({e})") from e

    path = Path(args.csv)
    if not path.is_file():
        raise SystemExit(f"找不到 CSV：{path}")

    texts: list[str] = []
    label_sets: list[list[str]] = []

    with path.open(encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            raise SystemExit("CSV 為空")
        for row in reader:
            if not row or not row[0].strip():
                continue
            t = row[0].strip()
            labs = [x.strip() for x in row[1:] if x.strip()]
            if not labs:
                continue
            texts.append(t)
            label_sets.append(labs)

    if len(texts) < 5:
        raise SystemExit("標註列數過少（<5），請先累積資料再訓練")

    mlb = MultiLabelBinarizer()
    Y = mlb.fit_transform(label_sets)
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), max_features=12000)
    X = vectorizer.fit_transform(texts)

    base = LogisticRegression(max_iter=300, class_weight="balanced")
    clf = OneVsRestClassifier(base)
    clf.fit(X, Y)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"vectorizer": vectorizer, "clf": clf, "mlb": mlb}, out)
    print(f"已寫入 {out.resolve()} ；標籤空間：{list(mlb.classes_)}")


if __name__ == "__main__":
    main()
