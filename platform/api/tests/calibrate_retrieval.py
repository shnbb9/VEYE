"""Measure the relevance floor of the index this deployment would search.

    python -m tests.calibrate_retrieval           the configured provider if it
                                                  is local; sends nothing
    python -m tests.calibrate_retrieval --live    an outside provider too: about
                                                  80 short made-up texts are sent

Synthetic documents and questions only, in a database made for it and thrown
away. It prints how the passages that answer score, how the nearest passage
scores for a question nothing answers, and what each possible floor would keep
and let through. The figure is a person's to choose: put it in MEASURED
(app/knowledge/relevance.py), or set VEYE_RETRIEVAL_MIN_SCORE.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tests.retrieval_questions import RELATED, UNRELATED


def knowledge_service(db: Session, folder: Path, embeddings):
    """The demonstration knowledge, all of it approved."""
    from app.knowledge.models import STATUS_ARCHIVED
    from app.knowledge.object_store import LocalFileKnowledgeObjectStore
    from app.knowledge.service import KnowledgeService
    from app.seed.knowledge import CONTENT_DIR, SEED_SOURCES

    service = KnowledgeService(db, LocalFileKnowledgeObjectStore(folder), embeddings)
    for spec in SEED_SOURCES:
        if spec.target_status == STATUS_ARCHIVED:
            continue
        source = service.create_source(title=spec.title, type=spec.type, scope_key=spec.scope_key, synthetic=True)
        service.attach_document(source, filename=spec.filename, content_type="text/markdown", data=(CONTENT_DIR / spec.filename).read_bytes(), synthetic=True)
        service.activate(source, approved_by="calibration")
    db.commit()
    return service


def measure(service) -> dict:
    from app.companion.providers.llm import DataClassification

    def ask(question: str):
        return service.search(question, limit=4, classification=DataClassification.GENERAL)

    right, first, missed = [], 0, []
    for question, title, headings in RELATED:
        hits = ask(question)
        answers = [h for h in hits if h.source_title == title and any(word.lower() in (h.heading or "").lower() for word in headings)]
        if answers:
            right.append((answers[0].score, question))
            first += hits[0] in answers
        else:
            missed.append(question)
    wrong = sorted(((ask(question)[0].score, question) for question in UNRELATED), reverse=True)
    return {"right": sorted(right), "wrong": wrong, "first": first, "missed": missed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.calibrate_retrieval")
    parser.add_argument("--live", action="store_true", help="send made-up texts to an outside provider")
    args = parser.parse_args(argv)
    from app.companion.providers.llm import leaves_veye
    from app.core.runtime import get_runtime
    from app.db import registry  # noqa: F401
    from app.db.base import Base

    embeddings = get_runtime().embeddings
    if not embeddings.describe()["configured"]:
        print(f"Nothing was measured. {embeddings.describe().get('reason')}")
        return 2
    if leaves_veye(embeddings) and not args.live:
        print(f"Nothing was sent. '{embeddings.index}' is outside Veye: add --live to send it about 80 short made-up texts.")
        return 2
    with tempfile.TemporaryDirectory(prefix="veye-calibrate-") as folder:
        engine = create_engine(f"sqlite:///{(Path(folder) / 'c.db').as_posix()}")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            found = measure(knowledge_service(db, Path(folder) / "objects", embeddings))
        engine.dispose()
    right, wrong = found["right"], found["wrong"]
    print(f"index {embeddings.index}: {len(RELATED)} questions with an answer, {len(UNRELATED)} without")
    print(f"the passage that answers was among the four nearest for {len(right)}, and the very nearest for {found['first']}")
    for question in found["missed"]:
        print(f"    not found: {question}")
    print("lowest scores of a passage that answers:")
    for score, question in right[:6]:
        print(f"    {score:.3f}  {question}")
    print("highest scores for a question nothing answers:")
    for score, question in wrong[:6]:
        print(f"    {score:.3f}  {question}")
    print("floor   answers kept   unrelated let through")
    scores = [s for s, _ in right] + [s for s, _ in wrong]
    low, high = min(scores), max(s for s, _ in right)
    for step in range(0, 13):
        floor = low + (high - low) * step / 20
        print(f"{floor:5.3f}   {sum(s >= floor for s, _ in right):3d} of {len(RELATED)}      {sum(s >= floor for s, _ in wrong):3d} of {len(UNRELATED)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
