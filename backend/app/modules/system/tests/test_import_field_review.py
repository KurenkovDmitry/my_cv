"""Тесты полевого review и применения выбранных изменений."""

from __future__ import annotations

import pytest

from app.modules.system.application.import_field_review import (
    apply_import_field_patches,
    build_applied_import_field_values,
    build_import_field_review,
)


def test_field_review_uses_stable_ids_in_lists() -> None:
    current = {
        "version": "portfolio.v1",
        "projects": [{"id": "alpha", "title": {"ru": "Старое", "en": "Old"}}],
    }
    candidate = {
        "version": "portfolio.v1",
        "projects": [{"id": "alpha", "title": {"ru": "Новое", "en": "New"}}],
    }

    review = build_import_field_review(current, candidate)

    assert {item["path"] for item in review} == {
        "/projects/@id=alpha/title/en",
        "/projects/@id=alpha/title/ru",
    }


def test_field_patch_uses_candidate_value_and_keeps_unselected_value() -> None:
    """Применяет подтверждённое candidate value и сохраняет невыбранное поле."""

    current = {
        "version": "portfolio.v1",
        "profile": {"displayName": {"ru": "Старое имя", "en": "Old name"}},
    }
    candidate = {
        "version": "portfolio.v1",
        "profile": {"displayName": {"ru": "Имя из CV", "en": "CV name"}},
    }

    next_payload, applied_paths = apply_import_field_patches(
        current,
        candidate,
        [{"path": "/profile/displayName/ru", "operation": "set", "value": "Имя из CV"}],
    )

    assert applied_paths == ["/profile/displayName/ru"]
    assert next_payload["profile"]["displayName"] == {"ru": "Имя из CV", "en": "Old name"}
    assert build_applied_import_field_values(
        next_payload,
        [{"path": "/profile/displayName/ru", "operation": "set"}],
    ) == {"/profile/displayName/ru": "Имя из CV"}


def test_field_patch_rejects_value_that_differs_from_reviewed_candidate() -> None:
    """Не приписывает подменённое request value исходному CV."""

    current = {"version": "portfolio.v1", "profile": {"headline": {"ru": "Старое"}}}
    candidate = {"version": "portfolio.v1", "profile": {"headline": {"ru": "Из CV"}}}

    with pytest.raises(ValueError, match="does not match the reviewed import candidate"):
        apply_import_field_patches(
            current,
            candidate,
            [{"path": "/profile/headline/ru", "operation": "set", "value": "Подмена"}],
        )


def test_field_review_aligns_experience_with_generated_candidate_id() -> None:
    """Одинаковая работа сравнивается по полям, даже если importer создал другой ID."""

    current = {
        "version": "portfolio.v1",
        "experience": [
            {
                "id": "t-bank-credit-products",
                "company": {"ru": "Т-Банк", "en": "T-Bank"},
                "role": {"ru": "Системный аналитик", "en": "System analyst"},
                "period": {"ru": "2024 — сейчас", "en": "2024 — present"},
            },
        ],
    }
    candidate = {
        "version": "portfolio.v1",
        "experience": [
            {
                "id": "t-bank-system-analyst-0",
                "company": {"ru": "Т-Банк", "en": "T-Bank"},
                "role": {"ru": "Системный аналитик", "en": "System analyst"},
                "period": {"ru": "2024–2026", "en": "2024–2026"},
            },
        ],
    }

    review = build_import_field_review(current, candidate)

    assert {item["path"] for item in review} == {
        "/experience/@id=t-bank-credit-products/period/en",
        "/experience/@id=t-bank-credit-products/period/ru",
    }


def test_field_review_does_not_guess_ambiguous_semantic_match() -> None:
    """Две одинаковые записи не сопоставляются автоматически без уникального кандидата."""

    current = {
        "version": "portfolio.v1",
        "education": [
            {"id": "course-a", "title": {"ru": "Курс", "en": "Course"}},
            {"id": "course-b", "title": {"ru": "Курс", "en": "Course"}},
        ],
    }
    candidate = {
        "version": "portfolio.v1",
        "education": [
            {"id": "generated-course", "title": {"ru": "Курс", "en": "Course"}},
        ],
    }

    review = build_import_field_review(current, candidate)

    assert any(item["path"] == "/education/@id=generated-course" for item in review)
    assert any(item["path"] == "/education/@id=course-a" for item in review)
    assert any(item["path"] == "/education/@id=course-b" for item in review)


def test_field_patch_can_merge_list_without_deleting_current_values() -> None:
    """Merge добавляет новые элементы списка и сохраняет существующие без дублей."""

    current = {
        "version": "portfolio.v1",
        "experience": [
            {
                "id": "job",
                "highlights": ["Текущее достижение", "Общее достижение"],
            },
        ],
    }
    candidate = {
        "version": "portfolio.v1",
        "experience": [
            {
                "id": "job",
                "highlights": ["Общее достижение", "Новое достижение"],
            },
        ],
    }

    review = build_import_field_review(current, candidate)
    highlights_review = next(item for item in review if item["path"].endswith("/highlights"))
    next_payload, applied_paths = apply_import_field_patches(
        current,
        candidate,
        [
            {
                "path": highlights_review["path"],
                "operation": "merge",
                "value": ["Общее достижение", "Новое достижение"],
            },
        ],
    )

    assert highlights_review["canMerge"] is True
    assert applied_paths == ["/experience/@id=job/highlights"]
    assert next_payload["experience"][0]["highlights"] == [
        "Текущее достижение",
        "Общее достижение",
        "Новое достижение",
    ]
