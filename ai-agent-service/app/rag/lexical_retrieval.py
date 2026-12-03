from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from app.rag.embeddings import tokenize


_FILLER = re.compile(
    r"请问|帮我|请解释|请说明|什么是|是什么|为什么|如何|怎么|有什么|哪些|多少|一下|"
    r"能否|请教|讲义中|资料中|课程中|有什么区别|区别|分别|比较|这一课|的|吗"
)
_ENGLISH_FILLER = frozenset(
    "a an about and are can compare difference different do does explain for give how in is it me "
    "of on or please tell than that the these this those to what when where which why with would".split()
)
_TERM = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+")
_MATH_ALIASES = (
    ("条件概率", "conditional probability"),
    ("联合概率", "joint probability"),
    ("边缘概率", "marginal probability"),
    ("贝叶斯公式", "贝叶斯定理", "bayes theorem", "bayes rule", "bayes formula"),
    ("全概率公式", "全概率定理", "law of total probability", "total probability theorem"),
    ("独立事件", "事件独立", "independent events", "event independence"),
    ("先验概率", "prior probability"),
    ("后验概率", "posterior probability"),
    ("期望值", "数学期望", "expected value", "mathematical expectation"),
    ("条件期望", "conditional expectation"),
    ("中心极限定理", "central limit theorem"),
    ("正态分布", "normal distribution", "gaussian distribution"),
    ("概率密度", "probability density"),
)


def _normalize_terms(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = re.sub(r"['’]s\b", "", normalized)
    return " ".join(_TERM.findall(normalized))


def _contains_term(text: str, term: str) -> bool:
    if not term.isascii():
        return term in text
    return f" {term} " in f" {text} "


def has_query_overlap(query: str, text: str) -> bool:
    """Reject unrelated class material rather than trusting a nearest-neighbor score alone."""
    normalized = _FILLER.sub(" ", query.lower())
    query_tokens = _TERM.findall(normalized)
    if len(query_tokens) == 1 and len(query_tokens[0]) == 1 and not query_tokens[0].isascii():
        return query_tokens[0] in text
    return bool(_matchable_terms(normalized) & _matchable_terms(text.lower()))


def _matchable_terms(text: str) -> set[str]:
    terms: set[str] = set()
    for term in _TERM.findall(text):
        if term.isascii():
            if term not in _ENGLISH_FILLER:
                terms.add(term)
        else:
            terms.update(term[index:index + 2] for index in range(len(term) - 1))
    return terms


@dataclass(frozen=True)
class LexicalDocument:
    document_id: str
    text: str


def bm25_scores(query: str, documents: list[LexicalDocument]) -> dict[str, float]:
    """Return normalized BM25 scores without adding a search dependency."""
    query_terms = tokenize(query)
    if not query_terms or not documents:
        return {}

    tokenized = [tokenize(document.text) for document in documents]
    average_length = sum(len(tokens) for tokens in tokenized) / max(len(tokenized), 1)
    document_frequency: Counter[str] = Counter()
    for tokens in tokenized:
        document_frequency.update(set(tokens))

    raw_scores: dict[str, float] = {}
    corpus_size = len(documents)
    k1 = 1.5
    b = 0.75
    for document, tokens in zip(documents, tokenized):
        frequencies = Counter(tokens)
        length_ratio = len(tokens) / max(average_length, 1.0)
        score = 0.0
        for term in query_terms:
            frequency = frequencies.get(term, 0)
            if frequency == 0:
                continue
            frequency_in_corpus = document_frequency.get(term, 0)
            inverse_document_frequency = math.log(
                1.0 + (corpus_size - frequency_in_corpus + 0.5) / (frequency_in_corpus + 0.5)
            )
            denominator = frequency + k1 * (1.0 - b + b * length_ratio)
            score += inverse_document_frequency * (frequency * (k1 + 1.0)) / denominator
        raw_scores[document.document_id] = score

    highest = max(raw_scores.values(), default=0.0)
    if highest <= 0:
        return {}
    return {document_id: score / highest for document_id, score in raw_scores.items() if score > 0}


class CourseQuery:
    """Lexical evidence for a question within one private course."""

    def __init__(self, question: str) -> None:
        normalized = _normalize_terms(question)
        blocks = _TERM.findall(_FILLER.sub(" ", normalized))
        self.words = {word for word in blocks if word.isascii() and word not in _ENGLISH_FILLER and len(word) > 1}
        self.phrases = {block for block in blocks if not block.isascii() and len(block) >= 2}
        if len(blocks) == 1 and not blocks[0].isascii():
            self.phrases.add(blocks[0])
        self.aliases = {
            term for group in _MATH_ALIASES if any(_contains_term(normalized, term) for term in group)
            for term in group
        }
        self.terms = " ".join(sorted(self.words | self.phrases | self.aliases))
        self.fragments = {part for phrase in self.phrases for part in _substrings(phrase)}

    def match(self, text: str) -> set[str]:
        text = _normalize_terms(text)
        matches = self.words.intersection(_TERM.findall(text))
        matches.update(phrase for phrase in self.phrases if phrase in text)
        matches.update(term for term in self.aliases if _contains_term(text, term))
        fragments = {part for part in self.fragments if part in text}
        # A single two-character overlap in a longer Chinese question is too weak.
        if any(len(part) == 3 for part in fragments) or len(fragments) >= 2:
            matches.update(fragments)
        return matches

    def strength(self, matches: set[str]) -> float:
        return sum(len(part.split()) if part.isascii() else len(part) / 2 for part in matches)


def _substrings(phrase: str) -> set[str]:
    if len(phrase) <= 3:
        return set()
    return {phrase[i:i + length] for length in (2, 3) for i in range(len(phrase) - length + 1)}
