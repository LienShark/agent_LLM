"""以 TF-IDF + 餘弦相似度從歷史列中找與當前 query 最接近的幾筆（輕量、免預訓練）。"""
from __future__ import annotations

import re
from typing import List, Tuple

# 相似度門檻：TF-IDF 用稍高；純 Jaccard（無 sklearn）用較低以免中文分塊過粗導致永遠匹配不到
_MIN_SIM_TFIDF = 0.08
_MIN_SIM_JACCARD = 0.02


def _jaccard_tokens(a: str, b: str) -> float:
    def tok(s: str) -> set:
        s = (s or "").lower()
        parts = re.findall(r"[\u4e00-\u9fff]{1,4}|\w+", s)
        singles = re.findall(r"[\u4e00-\u9fff]", s)
        return (set(parts) | set(singles)) if (parts or singles) else set()

    sa, sb = tok(a), tok(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def rank_by_tfidf_cosine(
    corpus_texts: List[str],
    query: str,
    top_k: int = 3,
) -> List[Tuple[int, float]]:
    """
    回傳 (corpus 索引, 相似度)，由高到低；corpus 不含 query。
    失敗時回傳空列表。
    """
    if not corpus_texts or not (query or "").strip():
        return []
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
    except ImportError:
        return _rank_jaccard(corpus_texts, query, top_k)

    # 中英混雜：字元 n-gram 較穩，不必分詞
    try:
        vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 5),
            min_df=1,
            max_features=8192,
        )
        all_docs = list(corpus_texts) + [query]
        mat = vectorizer.fit_transform(all_docs)
        qv = mat[-1]
        sims = cosine_similarity(qv, mat[:-1])[0]
    except ValueError:
        return _rank_jaccard(corpus_texts, query, top_k)

    ranked = sorted(enumerate(sims), key=lambda x: -x[1])[:top_k]
    return [(i, float(s)) for i, s in ranked if s >= _MIN_SIM_TFIDF]


def _rank_jaccard(corpus_texts: List[str], query: str, top_k: int) -> List[Tuple[int, float]]:
    scores = [(i, _jaccard_tokens(t, query)) for i, t in enumerate(corpus_texts)]
    scores.sort(key=lambda x: -x[1])
    return [(i, s) for i, s in scores[:top_k] if s >= _MIN_SIM_JACCARD]
