# Чек-лист готовности сайта-портфолио

Дата последней проверки: **2026-08-12**  
Нормативная база: [`rules/dop_rules.md`](../rules/dop_rules.md), [`rules/portfolio_architecture_plan_v4.md`](../rules/portfolio_architecture_plan_v4.md), [`rules/rules.md`](../rules/rules.md).

Документ является живым реестром готовности. Он не заменяет требования из `rules/`: если краткая формулировка ниже расходится с нормативом, действует норматив.

Текущая сводка: **5 готово · 32 частично · 12 не готово** из 49 проверяемых пунктов. Статус «Частично» теперь означает оставшийся функциональный, database/Redis или E2E-пробел, а не отсутствие запуска тестов: актуальный локальный набор проверок полностью проходит.

Последняя проверка запуска (2026-08-12):

- `npm run typecheck` — успешно;
- `npm test` — **9 passed** (`admin: 4`, `web: 5`);
- `npm run build --workspaces --if-present` — production-сборки admin и public успешно;
- полный Python-набор, совпадающий с backend job CI — **91 passed**;
- `git diff --check` — успешно.

## Как вести чек-лист

Допустимые статусы:

- ✅ **Готово** — все критерии приёмки выполнены, есть проверяемое доказательство и успешный тест;
- 🟡 **Частично** — реализована только часть критериев либо отсутствует обязательный тест;
- 🔴 **Не готово** — реализация отсутствует или существует критический блокер.

Правила обновления:

1. Статус меняется на «Готово» только вместе со ссылкой на реализацию и результатом проверки.
2. В графе «Тест» указывается команда, имя automated test либо воспроизводимый сценарий.
3. Ручная проверка не заменяет обязательный unit, integration или E2E-тест.
4. Если реализация меняет контракт, одновременно обновляются schema, API-документация и тесты.
5. Критическая проблема безопасности удерживает связанный пункт в статусе «Не готово» независимо от остальных результатов.
6. После проверки обновляются дата документа и, при наличии, commit SHA.

## 1. Архитектура и данные

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| ARC-01 | Физически разделённые public/admin/backend | ✅ Готово | Отдельные приложения и bundles; административный код не попадает в public bundle | [`apps/web`](../apps/web), [`apps/admin`](../apps/admin), [`backend`](../backend) | `npm run build:web`; `npm run build:admin` — успешно 2026-08-12 | Контролировать границы импортов в CI |
| ARC-02 | Вертикальные функциональные модули | 🟡 Частично | Каждый компонент имеет API, application/domain, infrastructure/cache, frontend API/business/types/UI/errors/tests/docs | [`backend/app/modules`](../backend/app/modules), [`modules`](../modules) | Архитектурного dependency test нет | Разделить крупные app-компоненты; довести experience, education, courses, skills, achievements, contacts, versions и import-export до полного шаблона |
| ARC-03 | PostgreSQL как источник истины | 🟡 Частично | Данные профиля и проектов читаются из PostgreSQL; hardcoded/in-memory реализации отсутствуют | [`content` repository](../backend/app/modules/content/infrastructure/sqlalchemy_repository.py), [`projects` repository](../backend/app/modules/projects/infrastructure/postgres_repository.py), [`profile` service](../backend/app/modules/profile/application/service.py) | Интеграционного теста с реальным PostgreSQL нет | Заменить in-memory/hardcoded profile и projects, добавить integration tests |
| ARC-04 | Redis cache-aside | 🔴 Не готово | Versioned keys, TTL, stampede protection, targeted invalidation и graceful fallback реализованы | [`redis_cache.py`](../backend/app/modules/projects/cache/redis_cache.py) | Реального Redis integration test нет | Реализовать Redis-адаптер и сценарии hit/miss/fallback/invalidation |
| ARC-05 | Версионируемая schema контента | 🟡 Частично | Полная schema validation выполняется при save/import/apply/publish/rollback; breaking change создаёт новую schema version | [`portfolio.v1.schema.json`](../schemas/portfolio.v1.schema.json), [`schema_validation.py`](../backend/app/modules/content/domain/schema_validation.py), [`content admin service`](../backend/app/modules/content/application/admin_service.py) | Полный Python-набор: 91 passed; schema validator и migration tests проходят | Описать и протестировать переход на следующую schema version |
| ARC-06 | Import/export и переносимость | 🟡 Частично | Полный экспорт переносимого контента и ассетов; импорт валидируется и не публикуется автоматически | [`system router`](../backend/app/modules/system/api/router.py), [`admin client`](../apps/admin/src/app/admin-dashboard-http-client.ts) | Нет полного migration/restore E2E | Добавить round-trip test на чистой БД |
| ARC-07 | Интерфейсы, фасады и ошибки | 🟡 Частично | Infrastructure скрыта за interfaces/facades; стабильные error codes; handlers не содержат бизнес-логику | [`backend/app/modules`](../backend/app/modules) | Import API возвращает стабильный `code/message/details/traceId`; focused tests входят в 91 passed; architecture test отсутствует | Ввести автоматическую проверку архитектурных границ и распространить единый error contract на оставшиеся endpoints |

## 2. Публичный сайт и административная панель

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| UI-01 | SPA с несколькими маршрутами | ✅ Готово | `/`, `/projects` и корректный 404 работают без включения admin bundle | [`router.tsx`](../apps/web/src/app/router.tsx), [`not-found`](../modules/not-found) | [`router.test.tsx`](../apps/web/src/app/router.test.tsx) | Добавить browser E2E для прямого открытия URL |
| UI-02 | Адаптивность 240 px — TV | ✅ Готово | Нет горизонтального overflow; ограничены header и длина строки; есть wearable и TV режимы | [`main.scss`](../apps/web/src/styles/main.scss), [`_variables.scss`](../packages/design-tokens/src/_variables.scss) | Нужны visual regression tests на ключевых ширинах | Добавить скриншотные тесты 240/320/768/1440/3840 px |
| UI-03 | Статический и динамический фон | ✅ Готово | По умолчанию статический режим; динамика включается явно и учитывает reduced motion | [`app.tsx`](../apps/web/src/app/app.tsx), [`main.scss`](../apps/web/src/styles/main.scss) | Frontend build/typecheck прошли | Добавить behavioural test переключения |
| UI-04 | No-code редактирование контента | 🟡 Частично | Все пользовательские разделы и медиа можно добавить, удалить, переставить и изменить без правки исходного кода | [`portfolio-content-editor.tsx`](../apps/admin/src/app/portfolio-content-editor.tsx) | У admin-приложения нет UI-тестов | Убрать оставшиеся hardcoded данные и покрыть CRUD E2E |
| UI-05 | Темы через админку | 🟡 Частично | Новая тема, палитра и стиль начинают работать без добавления theme ID/CSS в код | [`settings-panel.tsx`](../apps/web/src/app/settings-panel.tsx), [`app.tsx`](../apps/web/src/app/app.tsx) | Сейчас public UI знает только предопределённые темы | Ввести валидируемые design tokens и динамическое применение темы |
| UI-06 | Локализация и автоперевод | 🟡 Частично | RU для России, EN иначе; ручной выбор; новые locales и direction; автоматический перевод с ручной правкой | [`portfolio-content.ts`](../packages/shared-types/src/portfolio-content.ts), [`app.tsx`](../apps/web/src/app/app.tsx) | Только RU/EN; importer дублирует текст вместо перевода | Ввести locale registry, region resolver, translation provider и tests |
| UI-07 | Accessibility | 🟡 Частично | WCAG 2.2 AA, клавиатура, high contrast, weak-vision view, озвучивание страницы, reduced motion | [`main.scss`](../apps/web/src/styles/main.scss), [`app.tsx`](../apps/web/src/app/app.tsx) | Есть reduced-motion и частичное speech; полного accessibility audit нет | Реализовать настройки целиком и добавить axe/keyboard tests |
| UI-08 | SEO, Open Graph, sitemap, robots | 🟡 Частично | SSR/social preview корректен; существуют sitemap и robots.txt; значения берутся из контента | [`content router`](../backend/app/modules/content/api/router.py), [`index.html`](../apps/web/index.html) | Social metadata tests есть; sitemap/robots отсутствуют | Добавить sitemap/robots и убрать hardcoded social metadata |
| UI-09 | Необязательная аналитика не блокирует сайт | 🟡 Частично | При отказе от analytics портфолио остаётся полностью доступным | [`app.tsx`](../apps/web/src/app/app.tsx) | Блокировка/переход на `about:blank` удалены; отдельный reject-consent test отсутствует | Добавить behavioural/browser test отказа и подтвердить отсутствие analytics requests |
| UI-10 | Нет hardcoded персональных данных | 🔴 Не готово | Контакты, имя и социальные ссылки приходят только из валидированного контента | [`profile-page.tsx`](../modules/profile/ui/pages/profile-page.tsx), [`app.tsx`](../apps/web/src/app/app.tsx) | Статического secret/PII check нет | Удалить литералы и добавить CI-проверку |

## 3. Импорт CV и import report

Нормативный контракт: [раздел 19](../rules/portfolio_architecture_plan_v4.md#19-автоматическое-извлечение-данных-из-cv-и-резюме).

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| IMP-01 | Форматы PDF/DOCX/ODT/TXT/MD/HTML | 🟡 Частично | Каждый обязательный формат создаёт одинаково валидируемые draft и report; PDF содержит текстовый слой | [`service.py`](../tools/cv-importer/src/portfolio_cv_importer/application/service.py), [`office_text_extractor.py`](../tools/cv-importer/src/portfolio_cv_importer/extractors/office_text_extractor.py), [`README.md`](../tools/cv-importer/README.md) | DOCX/ODT fixtures и importer tests входят в 91 passed; изображения и OCR намеренно исключены | Добавить больше обезличенных fixtures и сквозной regression test с реальным PDF |
| IMP-02 | Предварительный draft | 🟡 Частично | Создаётся `portfolio.import.draft.yaml`, production не меняется | [`resume_portfolio_mapper.py`](../tools/cv-importer/src/portfolio_cv_importer/parsers/resume_portfolio_mapper.py) | Сейчас основной результат — JSON; YAML contract не закрыт | Добавить YAML exporter и schema validation |
| IMP-03 | Структурированный import report | 🟡 Частично | Report имеет version/ID/source digest и содержит found/missing/conflicts/confidence/provenance/comparisons/decisions/warnings/validation errors | [`models.py`](../tools/cv-importer/src/portfolio_cv_importer/domain/models.py), [`import_report_builder.py`](../tools/cv-importer/src/portfolio_cv_importer/application/import_report_builder.py), [`import_report.py`](../backend/app/modules/system/application/import_report.py), [`app.tsx`](../apps/admin/src/app/app.tsx) | Генерация, checksum, защищённое хранение, API, admin view и tests входят в 91 passed | Добавить отдельную JSON Schema import report и compatibility tests |
| IMP-04 | Полевое сравнение current ↔ imported | 🟡 Частично | Для каждого поля рядом видны current/imported/type/source/confidence/warnings и решение | [`app.tsx`](../apps/admin/src/app/app.tsx), [`import_field_review.py`](../backend/app/modules/system/application/import_field_review.py), [`import_report.py`](../backend/app/modules/system/application/import_report.py) | Values и decisions видны в field review; confidence/provenance доступны в отдельном report-блоке; browser E2E отсутствует | Показать confidence/provenance/warnings непосредственно у поля и добавить admin E2E |
| IMP-05 | Решения keep_current/replace/merge/skip | 🟡 Частично | Каждому полю назначается одно применимое решение; default — `keep_current`; bulk replace требует явного действия | [`import-review-state.ts`](../apps/admin/src/app/import-review-state.ts), [`requests.py`](../backend/app/modules/system/api/requests.py), [`admin_service.py`](../backend/app/modules/system/application/admin_service.py) | Admin 4 passed; backend decision/patch tests входят в 91 passed; E2E отсутствует | Добавить browser E2E для смешанного набора четырёх решений; ручное редактирование imported value пока не поддерживается и показывается read-only |
| IMP-06 | Семантическое сопоставление записей | 🟡 Частично | Опыт, образование, курсы, проекты и достижения связываются по нормализованным признакам; ambiguity создаёт conflict | [`import_field_review.py`](../backend/app/modules/system/application/import_field_review.py), [`resume_portfolio_mapper.py`](../tools/cv-importer/src/portfolio_cv_importer/parsers/resume_portfolio_mapper.py) | Однозначное нормализованное сопоставление реализовано и протестировано; ambiguity пока остаётся отдельными записями без специального conflict | Добавить conflict record и ручной выбор пары при неоднозначном совпадении; расширить matcher на courses/achievements |
| IMP-07 | Безопасная область кандидата | 🟡 Частично | Resume import предлагает только подтверждённые source fields; full replace и отсутствующие `remove` запрещены; итог полностью валидируется до backup | [`admin_service.py`](../backend/app/modules/system/application/admin_service.py), [`schema_validation.py`](../backend/app/modules/content/domain/schema_validation.py) | Provenance allowlist, resume field-only gate, schema validation и checksum tests входят в 91 passed | Добавить asset-reference preflight перед сохранением snapshot и E2E |
| IMP-08 | Sensitive confirmation | 🟡 Частично | Email, телефон, мессенджеры, адрес и закрытые ссылки требуют отдельного подтверждения; чувствительные значения маскируются в logs | [`import-review-state.ts`](../apps/admin/src/app/import-review-state.ts), [`app.tsx`](../apps/admin/src/app/app.tsx) | Frontend classifier и отдельный confirm реализованы; обязательный backend precondition и E2E отсутствуют | Добавить подтверждаемый sensitive token/flag в API и проверить audit/log redaction |
| IMP-09 | Optimistic concurrency и транзакция | 🟡 Частично | Review выдаёт `baseVersion`; stale apply получает conflict; schema проверяется до backup; draft/version/report/audit сохраняются атомарно | [`admin_service.py`](../backend/app/modules/system/application/admin_service.py), [`sqlalchemy_repository.py`](../backend/app/modules/content/infrastructure/sqlalchemy_repository.py) | Missing/stale baseVersion и transaction tests входят в 91 passed | Добавить конкурентный race integration test на реальном PostgreSQL |
| IMP-10 | Ручное подтверждение без автопубликации | 🟡 Частично | Пользователь редактирует и подтверждает draft; publish — отдельное действие | [`app.tsx`](../apps/admin/src/app/app.tsx), [`admin_service.py`](../backend/app/modules/system/application/admin_service.py) | Основной workflow есть, полного E2E нет | Добавить E2E с выборочным применением и отдельной публикацией |
| IMP-11 | Manual CI workflow | 🔴 Не готово | `workflow_dispatch: cv-import-preview` создаёт закрытые draft/report artifacts и не выводит PII | [`.github/workflows`](../.github/workflows) | Workflow отсутствует | Добавить workflow и тест безопасной упаковки artifact |
| IMP-12 | Реальный PDF regression test | 🔴 Не готово | Upload → extract → parse → report → review → selective apply → rollback проверен end-to-end | [`test_template_agnostic_parser.py`](../tools/cv-importer/tests/test_template_agnostic_parser.py) | Есть только синтетические parser tests | Добавить обезличенный PDF fixture и E2E без публикации PII |

## 4. История версий, backup и rollback

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| VER-01 | Неизменяемая история draft/published | 🟡 Частично | Каждое save/apply/publish/rollback создаёт новую версию с ID, author, timestamp, reason и source version; UPDATE/DELETE истории запрещены | [`0003_add_portfolio_snapshot_revisions.sql`](../backend/migrations/sql/0003_add_portfolio_snapshot_revisions.sql), [`sqlalchemy_repository.py`](../backend/app/modules/content/infrastructure/sqlalchemy_repository.py) | Repository/migration tests входят в 91 passed; migration отдельно проверена на PostgreSQL 16 | Backfill asset references для baseline revisions и определить безопасный retention |
| VER-02 | Просмотр и сравнение версий | 🟡 Частично | Admin умеет list/read/diff версий; большие payload загружаются по запросу | [`admin router`](../backend/app/modules/content/api/admin_router.py), [`admin client`](../apps/admin/src/app/admin-dashboard-http-client.ts), [`app.tsx`](../apps/admin/src/app/app.tsx) | Cursor-list API и UI списка реализованы; detail/diff и E2E отсутствуют | Добавить ленивое чтение payload, diff двух версий и admin test |
| VER-03 | Rollback контента | 🟡 Частично | Rollback проверяет актуальный checksum, полностью валидирует schema до backup, создаёт новую draft revision и audit, не удаляя историю | [`admin_service.py`](../backend/app/modules/content/application/admin_service.py), [`admin router`](../backend/app/modules/content/api/admin_router.py), [`app.tsx`](../apps/admin/src/app/app.tsx) | Backend/API tests входят в 91 passed; migration проверена на PostgreSQL 16; browser E2E отсутствует | Добавить admin browser E2E и asset-integrity preflight rollback |
| VER-04 | Backup и восстановление | 🟡 Частично | Backup создаётся до опасной операции; его digest проверяется; доступно отдельное восстановление непосредственно из bundle | [`admin_service.py`](../backend/app/modules/content/application/admin_service.py), [`system` module](../backend/app/modules/system) | Unit test подтверждает backup → новая revision → audit; direct backup restore отсутствует | Добавить restore из backup bundle со schema/checksum/version precondition и E2E |
| VER-05 | Deployment rollback | 🔴 Не готово | Хранятся минимум три проверенных release; health-check failure автоматически возвращает предыдущий | [`remote-deploy.sh`](../scripts/deploy/remote-deploy.sh) | Старые releases удаляются; rollback test отсутствует | Реализовать release retention и smoke-tested rollback |
| VER-06 | Retention | 🔴 Не готово | Политики versions/backups/import candidates/reports/logs исполняются автоматически и аудируются | [`.env.example`](../.env.example), [`remote-deploy.sh`](../scripts/deploy/remote-deploy.sh) | Есть настройки, но нет подтверждённого cleanup job | Добавить scheduled cleanup и tests |

## 5. Безопасность, CI/CD и эксплуатация

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| SEC-01 | Безопасная admin authentication | 🟡 Частично | Надёжный password hash/SSO, secure session, CSRF, audit, три уровня durable throttling | [`authentication`](../backend/app/modules/authentication), [`admin_access_throttle.py`](../backend/app/modules/authentication/application/admin_access_throttle.py) | CSRF/session присутствуют; throttling in-memory; Argon2/SSO отсутствуют | Перенести counters в Redis, добавить auth audit и security tests |
| SEC-02 | CORS, HTTPS и security headers | 🟡 Частично | Strict CORS, HSTS, CSP/frame-ancestors, trusted hosts, body/time limits | [`create_app.py`](../backend/app/bootstrap/create_app.py), [`site.https.conf.template`](../infrastructure/nginx/templates/site.https.conf.template) | CORS/HSTS есть; полного header test нет | Добавить CSP, TrustedHost и automated header test |
| SEC-03 | Dependency/secret/SAST/image scanning | 🟡 Частично | Все требуемые scanners работают; policy gate блокирует findings; отчёты сохраняются безопасно | [`ci.yml`](../.github/workflows/ci.yml), [`evaluate-security-reports.mjs`](../scripts/ci/evaluate-security-reports.mjs) | Audit/pip-audit/Trivy есть; secret scan/SAST и обязательный gate не закрыты | Добавить Gitleaks/Semgrep/image scan и fail-closed policy |
| SEC-04 | Production secrets не попадают в artifacts | 🔴 Не готово | Secret env существует только во временном защищённом канале и гарантированно уничтожается | [`cd.yml`](../.github/workflows/cd.yml) | Сейчас production env попадает в `artifacts/deploy` перед upload | Исключить env из artifacts, добавить guard test по составу artifact |
| SEC-05 | Сервер проверяется до передачи секретов | 🔴 Не готово | Host key и server identity marker проверены до SCP секретов и deploy | [`cd.yml`](../.github/workflows/cd.yml), [`remote-deploy.sh`](../scripts/deploy/remote-deploy.sh) | Marker проверяется после передачи env | Вынести identity preflight перед secret transfer |
| SEC-06 | Лицензии и vulnerability reports в admin | 🔴 Не готово | Требуемые artifacts формируются, проверяются policy и доступны в `/admin/system/*` | [`license-policy.yaml`](../config/license-policy.yaml), [`admin`](../apps/admin) | Страницы и API отсутствуют | Реализовать генерацию, ingest API и lazy-loaded UI |
| SEC-07 | Документация в admin | 🔴 Не готово | ADR/API/deploy/runbook доступны только авторизованному администратору | [`docs`](../docs), [`admin`](../apps/admin) | Admin routes отсутствуют | Добавить защищённые endpoints и UI |
| SEC-08 | Resource budget 4 ГБ RAM / 20–30 ГБ SSD | 🟡 Частично | Для всех production containers заданы limits; retention контролирует диск; тяжёлые scans выполняются вне production | [`docker-compose.production.yml`](../docker-compose.production.yml) | Limits заданы не всем сервисам; retention не исполняется | Настроить limits/reservations и disk preflight |
| SEC-09 | `rules/` отсутствует в Git/Docker/CI artifacts | 🔴 Не готово | Ни один файл `rules/` не tracked и не копируется в images/artifacts | [`backend/Dockerfile`](../backend/Dockerfile), [`.gitignore`](../.gitignore) | В Git отслеживаются SVG; Docker копирует `rules/custom avatars` | Перенести runtime-assets из `rules/`, удалить их из tracking безопасной миграцией |

## 6. Тестирование и доказательства качества

| ID | Требование | Статус | Критерии приёмки | Доказательство | Тест / проверка | Следующий шаг |
|---|---|---|---|---|---|---|
| TST-01 | TypeScript typecheck и frontend builds | ✅ Готово | Public и admin компилируются без ошибок | [`package.json`](../package.json) | `npm run typecheck`, `npm run build:web`, `npm run build:admin` — успешно 2026-08-12 | Оставить обязательным CI gate |
| TST-02 | Public frontend tests | 🟡 Частично | Покрыты routing, consent, locale, themes, accessibility и ключевые страницы | [`apps/web`](../apps/web) | `npm test`: public 5 tests passed 2026-08-12 | Расширить coverage и добавить browser E2E |
| TST-03 | Admin frontend tests | 🟡 Частично | Покрыты login, CRUD, import review, sensitive confirmation, versions и rollback | [`apps/admin/package.json`](../apps/admin/package.json), [`import-review-state.test.ts`](../apps/admin/src/app/import-review-state.test.ts) | `npm test`: admin 4 tests passed; пока покрыт в основном import review state | Добавить RTL/Playwright для login, CRUD, report, history и rollback |
| TST-04 | Backend unit/integration tests | 🟡 Частично | Все unit и integration tests проходят с PostgreSQL/Redis; migrations проверяются | [`backend/tests`](../backend/tests), [`backend/app/modules`](../backend/app/modules) | Полный CI-эквивалентный Python-набор: 91 passed; migration проверена на PostgreSQL 16 | Добавить полноценные PostgreSQL race и Redis integration tests |
| TST-05 | Сквозные сценарии | 🔴 Не готово | Public read, admin publish, import selective apply, version history, rollback и deploy rollback проверены E2E | Репозиторий | Сквозного набора нет | Добавить Playwright/API/Compose E2E pipeline |

## 7. Ближайший порядок закрытия

### Реализовано в текущем проходе

- [x] Добавлены DOCX и ODT extractors; обязательный scope зафиксирован как PDF/DOCX/ODT/TXT/MD/HTML.
- [x] Добавлен структурированный Import Report, защищённое хранение, API, просмотр и скачивание в admin.
- [x] Field review переведён на явные `keep_current/replace/merge/skip`, safe default и отдельный sensitive confirm.
- [x] Добавлены semantic ID alignment, CV-section allowlist, `baseVersion` и schema validation итогового draft.
- [x] Добавлены immutable content revisions, cursor-list истории и rollback как новая версия с backup/audit.
- [x] Добавлен стабильный Import API error contract `code/message/details/traceId` и клиентское отображение кода/trace ID.
- [x] Исправлено разрешение schema/preview paths при установленном backend package в Linux CI.
- [x] Добавлены frontend tests; `npm run typecheck`, `npm test`, production builds и полный Python-набор (91 test) прошли.

Отмеченные пункты означают, что код текущего прохода реализован и запускается. Статус функционального блока остаётся «Частично», если ниже явно указан оставшийся функциональный, database/Redis или browser E2E-пробел.

### P0 — до любого production deployment

- [ ] SEC-04 — исключить production secrets из CI artifacts.
- [ ] SEC-05 — проверять server identity до передачи секретов.
- [ ] IMP-05 — добавить browser E2E для смешанного набора `keep_current/replace/merge/skip`; editable user override пока осознанно read-only.
- [ ] IMP-07 — добавить asset-reference preflight до snapshot save/rollback и browser E2E.
- [ ] IMP-08 — добавить обязательное подтверждение чувствительных данных на API-границе и log-redaction test.
- [ ] IMP-09 — добавить конкурентный race test version/report/audit на реальном PostgreSQL.
- [ ] VER-01 — backfill ссылок на assets для baseline revisions, иначе старая версия может ссылаться на уже удалённый файл.

### P1 — функциональная полнота

- [ ] VER-01..VER-04 — backfill asset references baseline history; добавить version detail/diff и direct backup restore.
- [ ] IMP-01..IMP-03 — добавить YAML draft/schema, report schema/compatibility и больше fixtures.
- [ ] IMP-06 и IMP-12 — завершить ambiguous conflict handling и добавить сквозной PDF regression test.
- [ ] ARC-03..ARC-04 — PostgreSQL repositories и Redis cache-aside.
- [ ] UI-04..UI-10 — убрать hardcoded данные и завершить admin/localization/accessibility/SEO/consent.

### P2 — эксплуатационная зрелость

- [ ] VER-05..VER-06 — deployment rollback и retention.
- [ ] SEC-03, SEC-06, SEC-07 — security gates, reports, licenses и документация в admin.
- [ ] SEC-08..SEC-09 — resource budget и полное исключение `rules/` из поставки.
- [ ] TST-02..TST-05 — необходимое покрытие и E2E.

## 8. Шаблон записи о повторной проверке

| Дата | Commit SHA | Проверил | Изменённые ID | Команды / сценарии | Результат |
|---|---|---|---|---|---|
| YYYY-MM-DD | `<sha>` | `<имя>` | `IMP-03, VER-03` | `<команды или ссылка на CI>` | `<статусы и замечания>` |
| 2026-08-12 | working tree | Codex | `ARC-05, ARC-07, IMP-01, IMP-03, IMP-05, IMP-07, IMP-09, VER-01, VER-03, TST-01..04` | `npm run typecheck`; `npm test`; `npm run build --workspaces --if-present`; CI-эквивалентный `pytest` | Typecheck/build успешно; frontend 9 passed; Python 91 passed; незакрытое оставлено в разделах P0–P2 |
