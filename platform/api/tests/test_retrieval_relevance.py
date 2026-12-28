"""The floor under retrieval, measured on the questions it was set with
(tests/retrieval_questions.py). The local index only; `python -m
tests.calibrate_retrieval --live` measures Google's."""

from __future__ import annotations

from app.companion.providers.embeddings import HashingEmbeddingProvider
from app.core.config import settings
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from app.knowledge import relevance
from app.knowledge.models import STATUS_ACTIVE, KnowledgeSource
from app.knowledge.service import KnowledgeService
from app.seed.knowledge import seed_knowledge
from tests.retrieval_questions import RELATED, UNRELATED


def test_the_floor_keeps_every_answer_and_leaves_out_most_of_what_is_not_one(client):
    seed_knowledge()
    with SessionLocal() as db:
        runtime = get_runtime()
        service = KnowledgeService(db, runtime.object_store, runtime.embeddings)
        for source in db.query(KnowledgeSource).filter(KnowledgeSource.title.in_({q[1] for q in RELATED})):
            if source.status != STATUS_ACTIVE:
                service.activate(source, approved_by="test")
        db.commit()
        missed = [question for question, title, headings in RELATED
                  if not any(h.source_title == title and any(words in (h.heading or "") for words in headings)
                             for h in service.search(question, limit=4, only_used=True))]
        assert missed == []
        answered = [q for q in UNRELATED if service.search(q, limit=4, only_used=True)]
        # Shared words, on an index that matches words. Fewer is better; more
        # means that the floor no longer does what it was measured to do.
        assert len(answered) <= 8, answered


def test_an_index_nobody_has_measured_refuses_nothing(monkeypatch):
    assert relevance.floor_for(HashingEmbeddingProvider(256).index) == relevance.MEASURED["veye-hashing-256"]
    assert relevance.floor_for("a-model-nobody-measured@256/vertex") is None
    monkeypatch.setattr(settings, "retrieval_min_score", 0.4)
    assert relevance.floor_for("a-model-nobody-measured@256/vertex") == 0.4


def test_two_passages_that_say_the_same_are_one():
    one = "The Health Number runs from one to ten, and a lower number is better."
    assert relevance.says_the_same(one, one.upper() + "!")
    assert not relevance.says_the_same(one, "Food Choices has four portals, one for each kind of food.")
    assert not relevance.says_the_same("", "")
