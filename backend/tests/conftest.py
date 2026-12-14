"""Replay dated category examples against their actual, hash-checked pack."""
import pytest

from backend.app import knowledge


@pytest.fixture(params=["2026-12-07", "2026-12-14"])
def category_day(request, monkeypatch):
    if request.param == "2026-12-07":
        archived = ("category-risks-v0.1.1.json", "category-risks-v0.1.1.manifest.json")
        monkeypatch.setattr(knowledge, "PACK_FILES", tuple(
            archived if pair[0].startswith("category-risks-") else pair
            for pair in knowledge.PACK_FILES
        ))
    return request.param
