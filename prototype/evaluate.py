"""Top-3 retrieval hit rate on questions with known source papers.

Usage: python evaluate.py [eval/questions.json]
A question is a hit when one of the top 3 passages is from the expected paper
(and on the expected page, if the question gives one).
"""
import json
import sys
from pathlib import Path

from rag import answer


def is_hit(question, hits):
    return any(
        h["paper"] == question["paper"] and question.get("page") in (None, h["page"])
        for h in hits
    )


def main(path):
    questions = json.loads(Path(path).read_text(encoding="utf-8"))
    if not questions:
        sys.exit("No questions in file.")
    if len(questions) < 20:
        print(f"WARNING: only {len(questions)} questions; the rate is not meaningful below 20.")
    misses = []
    for q in questions:
        if not is_hit(q, answer.retrieve(q["question"], 3)):
            misses.append(q)
    total = len(questions)
    rate = 100 * (total - len(misses)) / total
    print(f"Top-3 hit rate: {rate:.0f}% ({total - len(misses)}/{total})")
    for q in misses:
        print(f"  MISS: {q['question']}  (expected {q['paper']} p.{q.get('page', '?')})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "eval/questions.json")
