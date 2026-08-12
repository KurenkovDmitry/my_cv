"""Полевой diff и безопасное применение выбранных изменений import candidate."""

from __future__ import annotations

from copy import deepcopy
import json
import re
from typing import Any


_MISSING = object()
_SYSTEM_ROOT_FIELDS = {"version", "draft", "needsManualReview"}
_STABLE_ITEM_PREFIX = "@id="
_SEMANTIC_IDENTITY_PATHS: dict[tuple[str, ...], tuple[tuple[str, ...], ...]] = {
    ("experience",): (("company",), ("role",)),
    ("projects",): (("slug",), ("title",)),
    ("education",): (("title",), ("programme",)),
    ("skills", "groups"): (("title",),),
    ("skills", "proofs"): (("title",), ("issuer",)),
}
_SEMANTIC_NORMALIZATION_PATTERN = re.compile(r"[^a-zа-яё0-9]+", re.IGNORECASE)


def build_import_field_review(
    current_payload: dict[str, object],
    candidate_payload: dict[str, object],
) -> list[dict[str, Any]]:
    """Строит Git-подобный список различий по отдельным полям документа."""

    review_fields: list[dict[str, Any]] = []
    aligned_candidate_payload = _align_candidate_item_ids(current_payload, candidate_payload)
    _collect_changes(current_payload, aligned_candidate_payload, [], review_fields)
    return review_fields


def apply_import_field_patches(
    current_payload: dict[str, object],
    candidate_payload: dict[str, object],
    requested_patches: list[dict[str, Any]],
) -> tuple[dict[str, object], list[str]]:
    """Применяет проверенный набор полевых изменений к копии текущего draft."""

    available_changes = {
        str(review_field["path"]): review_field
        for review_field in build_import_field_review(current_payload, candidate_payload)
    }
    if not requested_patches:
        raise ValueError("Field replace requires at least one selected field.")

    normalized_patches: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for requested_patch in requested_patches:
        path = requested_patch.get("path")
        operation = requested_patch.get("operation")
        if not isinstance(path, str) or not path.startswith("/") or len(path) > 512:
            raise ValueError("Every field patch must contain a valid JSON pointer path.")
        if path in seen_paths:
            raise ValueError(f"Field patch path '{path}' is duplicated.")
        if operation not in {"set", "remove", "merge"}:
            raise ValueError(f"Field patch '{path}' has an unsupported operation.")
        available_change = available_changes.get(path)
        expected_operation = available_change.get("operation") if available_change else None
        operation_matches_review = operation == expected_operation or (
            operation == "merge"
            and expected_operation == "set"
            and available_change is not None
            and available_change.get("canMerge") is True
        )
        if not operation_matches_review:
            raise ValueError(f"Field patch '{path}' is not present in the candidate review.")

        normalized_patch = dict(requested_patch)
        if operation == "remove":
            normalized_patch.pop("value", None)
        else:
            candidate_value = available_change.get("candidateValue")
            if "value" not in requested_patch or not _json_values_equal(
                requested_patch.get("value"),
                candidate_value,
            ):
                raise ValueError(
                    f"Field patch '{path}' value does not match the reviewed import candidate.",
                )
            normalized_patch["value"] = deepcopy(candidate_value)
        normalized_patches.append(normalized_patch)
        seen_paths.add(path)

    next_payload = deepcopy(current_payload)
    for normalized_patch in normalized_patches:
        path = str(normalized_patch["path"])
        operation = str(normalized_patch["operation"])
        path_segments = _decode_pointer(path)
        if not path_segments or path_segments[0] in _SYSTEM_ROOT_FIELDS:
            raise ValueError(f"Field patch '{path}' targets a protected root field.")

        if operation == "remove":
            _remove_path(next_payload, path_segments)
        elif operation == "merge":
            current_value = _get_path(next_payload, path_segments)
            merged_value = _merge_list_values(current_value, normalized_patch.get("value"))
            _set_path(next_payload, path_segments, merged_value)
        else:
            _set_path(next_payload, path_segments, deepcopy(normalized_patch.get("value")))

    return next_payload, [str(patch["path"]) for patch in normalized_patches]


def _json_values_equal(left_value: object, right_value: object) -> bool:
    """Сравнивает JSON-значения канонически, не смешивая bool и number."""

    try:
        return json.dumps(
            left_value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ) == json.dumps(
            right_value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError):
        return type(left_value) is type(right_value) and left_value == right_value


def build_applied_import_field_values(
    applied_payload: dict[str, object],
    field_patches: list[dict[str, Any]],
) -> dict[str, object]:
    """Возвращает фактически сохранённые значения для защищённого Import Report.

    Значения читаются из уже применённого payload, а не из недоверенного request.
    Для remove фиксируется `None`, не раскрывая удалённое текущее значение.
    """

    applied_values: dict[str, object] = {}
    for field_patch in field_patches:
        field_path = field_patch.get("path")
        operation = field_patch.get("operation")
        if not isinstance(field_path, str) or not field_path.startswith("/"):
            raise ValueError("Every field patch must contain a valid JSON pointer path.")
        if operation == "remove":
            applied_values[field_path] = None
            continue
        applied_values[field_path] = deepcopy(
            _get_path(applied_payload, _decode_pointer(field_path)),
        )
    return applied_values


def _collect_changes(
    current_value: Any,
    candidate_value: Any,
    path_segments: list[str],
    target: list[dict[str, Any]],
) -> None:
    if current_value is not _MISSING and candidate_value is not _MISSING and current_value == candidate_value:
        return

    if isinstance(current_value, dict) and isinstance(candidate_value, dict):
        all_keys = sorted(set(current_value) | set(candidate_value))
        for key in all_keys:
            if not path_segments and key in _SYSTEM_ROOT_FIELDS:
                continue
            _collect_changes(
                current_value.get(key, _MISSING),
                candidate_value.get(key, _MISSING),
                [*path_segments, key],
                target,
            )
        return

    if isinstance(current_value, list) and isinstance(candidate_value, list):
        current_by_id = _index_stable_items(current_value)
        candidate_by_id = _index_stable_items(candidate_value)
        if current_by_id is not None and candidate_by_id is not None and (current_by_id or candidate_by_id):
            stable_ids = list(candidate_by_id)
            stable_ids.extend(item_id for item_id in current_by_id if item_id not in candidate_by_id)
            for item_id in stable_ids:
                _collect_changes(
                    current_by_id.get(item_id, _MISSING),
                    candidate_by_id.get(item_id, _MISSING),
                    [*path_segments, f"{_STABLE_ITEM_PREFIX}{item_id}"],
                    target,
                )
            return

    path = _encode_pointer(path_segments)
    operation = "remove" if candidate_value is _MISSING else "set"
    target.append(
        {
            "path": path,
            "section": path_segments[0] if path_segments else "root",
            "label": _build_field_label(path_segments),
            "operation": operation,
            "changeKind": _resolve_change_kind(current_value, candidate_value),
            "hasCurrentValue": current_value is not _MISSING,
            "hasCandidateValue": candidate_value is not _MISSING,
            "currentValue": None if current_value is _MISSING else deepcopy(current_value),
            "candidateValue": None if candidate_value is _MISSING else deepcopy(candidate_value),
            "canMerge": isinstance(current_value, list) and isinstance(candidate_value, list),
        },
    )


def _index_stable_items(values: list[Any]) -> dict[str, dict[str, Any]] | None:
    if not values:
        return {}

    indexed_items: dict[str, dict[str, Any]] = {}
    for value in values:
        if not isinstance(value, dict):
            return None
        item_id = value.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in indexed_items:
            return None
        indexed_items[item_id] = value
    return indexed_items


def _align_candidate_item_ids(
    current_payload: dict[str, object],
    candidate_payload: dict[str, object],
) -> dict[str, object]:
    """Возвращает candidate-копию с ID однозначно сопоставленных бизнес-записей.

    Импортёр не знает ручные ID текущего портфолио и создаёт новые. До diff мы
    переносим ID только при единственном точном совпадении нормализованного
    смыслового ключа. Неоднозначные записи остаются отдельными и требуют review.
    """

    aligned_candidate_payload = deepcopy(candidate_payload)
    _align_nested_value(current_payload, aligned_candidate_payload, ())
    return aligned_candidate_payload


def _align_nested_value(current_value: Any, candidate_value: Any, path: tuple[str, ...]) -> None:
    """Рекурсивно выравнивает ID в известных списках, не меняя входные документы."""

    if isinstance(current_value, dict) and isinstance(candidate_value, dict):
        for key, nested_candidate_value in candidate_value.items():
            if key in current_value:
                _align_nested_value(current_value[key], nested_candidate_value, (*path, key))
        return

    if not isinstance(current_value, list) or not isinstance(candidate_value, list):
        return

    identity_paths = _SEMANTIC_IDENTITY_PATHS.get(path)
    if identity_paths is None:
        return

    current_items = [item for item in current_value if isinstance(item, dict)]
    candidate_items = [item for item in candidate_value if isinstance(item, dict)]
    current_ids = {
        item_id
        for item in current_items
        if isinstance((item_id := item.get("id")), str) and item_id
    }
    reserved_current_ids = {
        item_id
        for item in candidate_items
        if isinstance((item_id := item.get("id")), str) and item_id in current_ids
    }

    semantic_index: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for current_item in current_items:
        current_item_id = current_item.get("id")
        if not isinstance(current_item_id, str) or not current_item_id:
            continue
        semantic_key = _build_semantic_key(current_item, identity_paths)
        if semantic_key:
            semantic_index.setdefault(semantic_key, []).append(current_item)

    for candidate_item in candidate_items:
        candidate_item_id = candidate_item.get("id")
        if isinstance(candidate_item_id, str) and candidate_item_id in current_ids:
            continue

        semantic_key = _build_semantic_key(candidate_item, identity_paths)
        matching_items = [
            current_item
            for current_item in semantic_index.get(semantic_key, [])
            if current_item.get("id") not in reserved_current_ids
        ]
        if len(matching_items) != 1:
            continue

        matched_item_id = matching_items[0].get("id")
        if isinstance(matched_item_id, str):
            candidate_item["id"] = matched_item_id
            reserved_current_ids.add(matched_item_id)


def _build_semantic_key(
    item: dict[str, Any],
    identity_paths: tuple[tuple[str, ...], ...],
) -> tuple[str, ...]:
    """Строит нормализованный ключ из устойчивых бизнес-полей одной записи."""

    normalized_values = tuple(
        normalized_value
        for identity_path in identity_paths
        if (normalized_value := _normalize_identity_value(_read_nested_value(item, identity_path)))
    )
    return normalized_values


def _read_nested_value(item: dict[str, Any], path: tuple[str, ...]) -> Any:
    """Безопасно читает вложенное значение для построения смыслового ключа."""

    current_value: Any = item
    for path_segment in path:
        if not isinstance(current_value, dict):
            return None
        current_value = current_value.get(path_segment)
    return current_value


def _normalize_identity_value(value: Any) -> str:
    """Нормализует строку или локализованный текст без нечёткого угадывания."""

    if isinstance(value, dict):
        localized_values = [value.get("ru"), value.get("en")]
        value = next(
            (localized_value for localized_value in localized_values if isinstance(localized_value, str) and localized_value),
            "",
        )
    if not isinstance(value, str):
        return ""
    return _SEMANTIC_NORMALIZATION_PATTERN.sub("", value.casefold())


def _resolve_change_kind(current_value: Any, candidate_value: Any) -> str:
    if current_value is _MISSING:
        return "added"
    if candidate_value is _MISSING:
        return "removed"
    return "changed"


def _build_field_label(path_segments: list[str]) -> str:
    readable_segments = [
        segment.removeprefix(_STABLE_ITEM_PREFIX) if segment.startswith(_STABLE_ITEM_PREFIX) else segment
        for segment in path_segments
    ]
    return " / ".join(readable_segments)


def _encode_pointer(path_segments: list[str]) -> str:
    return "/" + "/".join(segment.replace("~", "~0").replace("/", "~1") for segment in path_segments)


def _decode_pointer(path: str) -> list[str]:
    return [segment.replace("~1", "/").replace("~0", "~") for segment in path.removeprefix("/").split("/")]


def _set_path(root: dict[str, object], path_segments: list[str], value: Any) -> None:
    parent, final_segment = _resolve_parent(root, path_segments, create_missing=True)
    if isinstance(parent, dict):
        parent[final_segment] = value
        return

    if isinstance(parent, list):
        item_index = _find_list_item_index(parent, final_segment)
        if item_index is None:
            if final_segment.startswith(_STABLE_ITEM_PREFIX):
                parent.append(value)
                return
            raise ValueError(f"List target '{final_segment}' does not exist.")
        parent[item_index] = value
        return

    raise ValueError("Field patch parent is not a container.")


def _get_path(root: dict[str, object], path_segments: list[str]) -> Any:
    """Читает существующее значение по проверенному JSON pointer с поддержкой stable ID."""

    current_value: Any = root
    for path_segment in path_segments:
        if isinstance(current_value, dict):
            if path_segment not in current_value:
                raise ValueError(f"Field path segment '{path_segment}' does not exist.")
            current_value = current_value[path_segment]
            continue
        if isinstance(current_value, list):
            item_index = _find_list_item_index(current_value, path_segment)
            if item_index is None:
                raise ValueError(f"List target '{path_segment}' does not exist.")
            current_value = current_value[item_index]
            continue
        raise ValueError(f"Path segment '{path_segment}' does not point to a container.")
    return current_value


def _merge_list_values(current_value: Any, candidate_value: Any) -> list[Any]:
    """Объединяет списки без удаления текущих и без появления точных дублей."""

    if not isinstance(current_value, list) or not isinstance(candidate_value, list):
        raise ValueError("Merge operation is available only when both field values are lists.")

    merged_values = deepcopy(current_value)
    for candidate_item in candidate_value:
        if candidate_item not in merged_values:
            merged_values.append(deepcopy(candidate_item))
    return merged_values


def _remove_path(root: dict[str, object], path_segments: list[str]) -> None:
    parent, final_segment = _resolve_parent(root, path_segments, create_missing=False)
    if isinstance(parent, dict):
        parent.pop(final_segment, None)
        return
    if isinstance(parent, list):
        item_index = _find_list_item_index(parent, final_segment)
        if item_index is not None:
            parent.pop(item_index)


def _resolve_parent(root: dict[str, object], path_segments: list[str], *, create_missing: bool) -> tuple[Any, str]:
    if len(path_segments) == 1:
        return root, path_segments[0]

    current: Any = root
    for segment_index, segment in enumerate(path_segments[:-1]):
        next_segment = path_segments[segment_index + 1]
        if isinstance(current, dict):
            if segment not in current:
                if not create_missing:
                    return {}, path_segments[-1]
                current[segment] = [] if next_segment.startswith(_STABLE_ITEM_PREFIX) else {}
            current = current[segment]
            continue

        if isinstance(current, list):
            item_index = _find_list_item_index(current, segment)
            if item_index is None:
                if not create_missing or not segment.startswith(_STABLE_ITEM_PREFIX):
                    raise ValueError(f"List target '{segment}' does not exist.")
                new_item: dict[str, Any] = {"id": segment.removeprefix(_STABLE_ITEM_PREFIX)}
                current.append(new_item)
                current = new_item
            else:
                current = current[item_index]
            continue

        raise ValueError(f"Path segment '{segment}' does not point to a container.")

    return current, path_segments[-1]


def _find_list_item_index(values: list[Any], selector: str) -> int | None:
    if selector.startswith(_STABLE_ITEM_PREFIX):
        target_id = selector.removeprefix(_STABLE_ITEM_PREFIX)
        return next(
            (
                item_index
                for item_index, item in enumerate(values)
                if isinstance(item, dict) and item.get("id") == target_id
            ),
            None,
        )

    if selector.isdigit():
        numeric_index = int(selector)
        return numeric_index if numeric_index < len(values) else None
    return None
