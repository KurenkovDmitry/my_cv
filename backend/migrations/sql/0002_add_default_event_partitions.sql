-- Default-партиции гарантируют, что mutation-path не зависит от ручного
-- создания календарной партиции перед началом нового дня или месяца.
-- Для небольшого portfolio-сервера эти партиции остаются безопасным fallback;
-- последующее обслуживание может переносить диапазоны в отдельные partitions.

CREATE TABLE IF NOT EXISTS analytics.session_daily_default
  PARTITION OF analytics.session_daily DEFAULT;

COMMENT ON TABLE analytics.session_daily_default IS
'Fallback-партиция дневных агрегатов сессий, когда отдельный календарный диапазон не создан.';

CREATE TABLE IF NOT EXISTS analytics.section_view_daily_default
  PARTITION OF analytics.section_view_daily DEFAULT;

COMMENT ON TABLE analytics.section_view_daily_default IS
'Fallback-партиция дневных агрегатов просмотров секций.';

CREATE TABLE IF NOT EXISTS analytics.section_click_daily_default
  PARTITION OF analytics.section_click_daily DEFAULT;

COMMENT ON TABLE analytics.section_click_daily_default IS
'Fallback-партиция дневных агрегатов кликов по действиям.';

CREATE TABLE IF NOT EXISTS audit.admin_action_log_default
  PARTITION OF audit.admin_action_log DEFAULT;

COMMENT ON TABLE audit.admin_action_log_default IS
'Fallback-партиция административного аудита, предотвращающая потерю mutation-операций.';
