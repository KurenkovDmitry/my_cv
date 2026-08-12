"""Контрактные тесты операционных SQL-миграций."""

from pathlib import Path

MIGRATION_DIRECTORY = Path(__file__).resolve().parents[1] / "migrations" / "sql"
PARTITIONED_PARENT_TABLES = (
    "analytics.session_daily",
    "analytics.section_view_daily",
    "analytics.section_click_daily",
    "audit.admin_action_log",
)


def test_every_partitioned_event_table_has_default_partition() -> None:
    """Не позволяет снова оставить запись аналитики или аудита без целевой партиции."""

    migration_sql = "\n".join(
        migration_path.read_text(encoding="utf-8")
        for migration_path in sorted(MIGRATION_DIRECTORY.glob("*.sql"))
    )

    for parent_table_name in PARTITIONED_PARENT_TABLES:
        assert f"PARTITION OF {parent_table_name} DEFAULT" in migration_sql


def test_snapshot_revision_history_is_database_immutable() -> None:
    """Проверяет наличие таблицы истории и DB-защиты от UPDATE/DELETE."""

    migration_sql = "\n".join(
        migration_path.read_text(encoding="utf-8")
        for migration_path in sorted(MIGRATION_DIRECTORY.glob("*.sql"))
    )

    assert "CREATE TABLE IF NOT EXISTS public.portfolio_snapshot_revision" in migration_sql
    assert "BEFORE UPDATE OR DELETE ON public.portfolio_snapshot_revision" in migration_sql
    assert "source_revision_id uuid NULL" in migration_sql
    assert "ADD COLUMN IF NOT EXISTS current_revision_id uuid NULL" in migration_sql
    assert "FOREIGN KEY (current_revision_id)" in migration_sql
