"""Разрешение read-only ресурсов монорепозитория в CI, Docker и local runtime."""

from __future__ import annotations

from pathlib import Path


def resolve_repository_resource(relative_path: str) -> Path:
    """Находит внешний ресурс без привязки к пути установленного Python package.

    Backend устанавливается как wheel и поэтому ``__file__`` может находиться в
    site-packages. В CI процесс запускается из корня репозитория, а в Docker —
    из ``/app/backend``; поиск по текущему каталогу и его родителям покрывает
    оба варианта. Поиск по родителям исходного модуля сохраняет local/source
    сценарий и не выполняет сетевых обращений.
    """

    normalized_relative_path = Path(relative_path)
    if normalized_relative_path.is_absolute() or ".." in normalized_relative_path.parts:
        raise ValueError("Repository resource path must be safe and relative.")

    candidate_roots = [Path.cwd(), *Path.cwd().parents]
    module_path = Path(__file__).resolve()
    candidate_roots.extend([module_path.parent, *module_path.parents])

    visited_roots: set[Path] = set()
    for candidate_root in candidate_roots:
        resolved_root = candidate_root.resolve()
        if resolved_root in visited_roots:
            continue
        visited_roots.add(resolved_root)
        candidate_path = resolved_root / normalized_relative_path
        if candidate_path.is_file():
            return candidate_path

    raise FileNotFoundError(f"Required repository resource is unavailable: {relative_path}")
