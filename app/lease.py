"""Lease Q&A: find the lease clauses that answer a staff question, then answer with citations.

Retrieval is BM25 keyword search over the lease sections, written with the standard
library, so it needs no API key and no embeddings service.

- With ANTHROPIC_API_KEY set, Claude writes the answer from the retrieved clauses and must
  cite clause numbers. Citations it invents are removed.
- Without a key, the best-matching clause is returned as an extract, labelled as such.
- If no clause scores high enough, both modes say the lease does not cover the question.
"""

import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field

LEASE_PATH = Path(__file__).resolve().parent.parent / "leases" / "sample_lease.md"
MODEL = "claude-opus-5-5"
K1, B = 1.5, 0.75
MIN_SCORE = 2.0  # below this, the lease is treated as not covering the question

NOT_COVERED = "The lease does not appear to cover this. Please check with a manager."

HEADING = re.compile(r"^## (\d+\.\d+) (.+)$", re.M)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
    "how", "i", "if", "in", "is", "it", "its", "my", "of", "on", "or", "our", "should",
    "that", "the", "their", "there", "this", "to", "we", "what", "when", "who", "will",
    "with", "would", "you", "your", "me", "get", "long", "much", "gets",
}


def stem(word: str) -> str:
    """Very small stemmer: plurals, -ed and -ing, with a doubled consonant undone (clogged -> clog)."""
    if word.endswith("ing") and len(word) > 5:
        base = word[:-3]
    elif word.endswith("ed") and len(word) > 4:
        base = word[:-2]
    elif word.endswith("s") and len(word) > 3 and not word.endswith("ss"):
        base = word[:-1]
    else:
        return word
    if len(base) > 2 and base[-1] == base[-2] and base[-1] not in "lsz":
        base = base[:-1]
    return base


def tokenize(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(w) for w in words if w not in STOPWORDS]


def load_clauses(path: Path = LEASE_PATH) -> List[dict]:
    text = Path(path).read_text()
    matches = list(HEADING.finditer(text))
    clauses = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        clauses.append({
            "clause_id": match.group(1),
            "title": match.group(2).strip(),
            "text": text[match.end():end].strip(),
        })
    return clauses


class LeaseIndex:
    def __init__(self, clauses: List[dict]):
        self.clauses = clauses
        self.docs = [tokenize(c["title"] + " " + c["text"]) for c in clauses]
        self.term_counts = [Counter(doc) for doc in self.docs]
        self.avg_len = sum(len(d) for d in self.docs) / len(self.docs)
        n_docs = len(self.docs)
        doc_freq = Counter()
        for doc in self.docs:
            doc_freq.update(set(doc))
        self.idf = {
            term: math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
            for term, df in doc_freq.items()
        }

    def search(self, question: str, k: int = 3):
        """Return up to k (clause, score) pairs, best first. Clauses scoring 0 are dropped."""
        query_terms = set(tokenize(question))
        scored = []
        for i, (counts, doc) in enumerate(zip(self.term_counts, self.docs)):
            score = 0.0
            for term in query_terms:
                tf = counts.get(term, 0)
                if not tf:
                    continue
                length_norm = 1 - B + B * len(doc) / self.avg_len
                score += self.idf[term] * tf * (K1 + 1) / (tf + K1 * length_norm)
            if score > 0:
                scored.append((score, i))
        scored.sort(reverse=True)
        return [(self.clauses[i], round(score, 3)) for score, i in scored[:k]]


@lru_cache(maxsize=1)
def get_index() -> LeaseIndex:
    return LeaseIndex(load_clauses())


def _citation(clause: dict) -> dict:
    return {"clause_id": clause["clause_id"], "title": clause["title"]}


def answer_keyword(question: str, index: LeaseIndex) -> dict:
    hits = index.search(question, k=3)
    if not hits or hits[0][1] < MIN_SCORE:
        return {"answer": NOT_COVERED, "citations": [], "grounded": False,
                "source": "keyword-extract"}
    clause, _ = hits[0]
    return {"answer": clause["text"], "citations": [_citation(clause)],
            "grounded": True, "source": "keyword-extract"}


class LeaseAnswer(BaseModel):
    answer: str = Field(description="Plain-English answer in 1 to 3 sentences")
    cited_clause_ids: List[str] = Field(description="Clause numbers such as '4.2' that support the answer")
    grounded: bool = Field(description="False if the clauses provided do not answer the question")


LEASE_SYSTEM_PROMPT = """You answer questions about a residential lease for property staff.
Use ONLY the clauses provided. Cite the clause numbers you relied on.
If the clauses do not answer the question, set grounded to false and say so. Do not guess."""


def answer_claude(question: str, hits) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    context = "\n\n".join(
        f"Clause {clause['clause_id']} - {clause['title']}\n{clause['text']}"
        for clause, _ in hits
    )
    response = client.messages.parse(
        model=MODEL,
        max_tokens=1000,
        system=LEASE_SYSTEM_PROMPT,
        messages=[{"role": "user",
                   "content": f"Clauses:\n\n{context}\n\nQuestion: {question}"}],
        output_format=LeaseAnswer,
    )
    parsed = response.parsed_output
    retrieved = {clause["clause_id"]: clause for clause, _ in hits}
    citations = [_citation(retrieved[cid]) for cid in parsed.cited_clause_ids if cid in retrieved]
    grounded = parsed.grounded and bool(citations)
    return {
        "answer": parsed.answer if grounded else NOT_COVERED,
        "citations": citations if grounded else [],
        "grounded": grounded,
        "source": f"claude:{MODEL}",
    }


def ask(question: str) -> dict:
    index = get_index()
    if os.environ.get("ANTHROPIC_API_KEY"):
        # Claude decides whether the lease covers the question, so keyword scores
        # don't gate it. Give it the 5 best matches and let it judge.
        hits = index.search(question, k=5)
        if not hits:
            return {"answer": NOT_COVERED, "citations": [], "grounded": False,
                    "source": f"claude:{MODEL}"}
        return answer_claude(question, hits)
    return answer_keyword(question, index)
