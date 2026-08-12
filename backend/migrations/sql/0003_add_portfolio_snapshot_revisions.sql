CREATE TABLE IF NOT EXISTS public.portfolio_snapshot_revision (
  revision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  revision_sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
  snapshot_kind text NOT NULL,
  content_schema_version text NOT NULL,
  content_json jsonb NOT NULL,
  content_checksum_sha256 text NOT NULL,
  published_locale_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
  referenced_asset_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
  source_action text NOT NULL,
  source_revision_id uuid NULL
    REFERENCES public.portfolio_snapshot_revision (revision_id) ON DELETE RESTRICT,
  source_reference text NULL,
  created_by_actor text NOT NULL,
  request_id text NULL,
  created_at timestamptz NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_portfolio_snapshot_revision_kind
    CHECK (snapshot_kind IN ('draft', 'published')),
  CONSTRAINT ck_portfolio_snapshot_revision_locale_codes_array
    CHECK (jsonb_typeof(published_locale_codes) = 'array'),
  CONSTRAINT ck_portfolio_snapshot_revision_asset_ids_array
    CHECK (jsonb_typeof(referenced_asset_ids) = 'array')
);

COMMENT ON TABLE public.portfolio_snapshot_revision IS
'Неизменяемая история сохранений draft и published snapshot для просмотра и rollback.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.revision_id IS
'Стабильный идентификатор версии, который принимает rollback API.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.revision_sequence IS
'Глобальный монотонный номер версии для cursor-pagination.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.snapshot_kind IS
'Тип исходного сохранения: draft или published.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.content_schema_version IS
'Версия схемы сохранённого payload.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.content_json IS
'Полная неизменяемая копия payload на момент административной операции.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.content_checksum_sha256 IS
'Контрольная сумма payload для контроля целостности и сравнения.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.published_locale_codes IS
'Список локалей, находившихся в snapshot на момент сохранения.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.referenced_asset_ids IS
'Список asset id, которые необходимы для надёжного восстановления версии.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.source_action IS
'Причина версии: draft_save, publish, import_apply, rollback или baseline_migration.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.source_revision_id IS
'Версия-источник, если запись появилась в результате rollback.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.source_reference IS
'Идентификатор import candidate или другого внешнего инициатора операции.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.created_by_actor IS
'Администратор или системный процесс, создавший версию.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.request_id IS
'Идентификатор исходного запроса для связи с audit log.';
COMMENT ON COLUMN public.portfolio_snapshot_revision.created_at IS
'Неизменяемый момент создания версии.';

CREATE INDEX IF NOT EXISTS ix_portfolio_snapshot_revision_kind_sequence
  ON public.portfolio_snapshot_revision (snapshot_kind, revision_sequence DESC);
CREATE INDEX IF NOT EXISTS ix_portfolio_snapshot_revision_checksum
  ON public.portfolio_snapshot_revision (content_checksum_sha256);
CREATE INDEX IF NOT EXISTS ix_portfolio_snapshot_revision_asset_ids
  ON public.portfolio_snapshot_revision USING GIN (referenced_asset_ids);

INSERT INTO public.portfolio_snapshot_revision (
  snapshot_kind,
  content_schema_version,
  content_json,
  content_checksum_sha256,
  published_locale_codes,
  referenced_asset_ids,
  source_action,
  created_by_actor,
  created_at
)
SELECT
  current_snapshot.snapshot_kind,
  current_snapshot.content_schema_version,
  current_snapshot.content_json,
  current_snapshot.content_checksum_sha256,
  current_snapshot.published_locale_codes,
  '[]'::jsonb,
  'baseline_migration',
  'database-migration',
  current_snapshot.updated_at
FROM public.portfolio_snapshot AS current_snapshot
WHERE NOT EXISTS (
  SELECT 1
  FROM public.portfolio_snapshot_revision AS existing_revision
  WHERE existing_revision.snapshot_kind = current_snapshot.snapshot_kind
    AND existing_revision.content_checksum_sha256 = current_snapshot.content_checksum_sha256
);

ALTER TABLE public.portfolio_snapshot
  ADD COLUMN IF NOT EXISTS current_revision_id uuid NULL;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM pg_constraint
    WHERE conname = 'fk_portfolio_snapshot_current_revision'
      AND conrelid = 'public.portfolio_snapshot'::regclass
  ) THEN
    ALTER TABLE public.portfolio_snapshot
      ADD CONSTRAINT fk_portfolio_snapshot_current_revision
      FOREIGN KEY (current_revision_id)
      REFERENCES public.portfolio_snapshot_revision (revision_id)
      ON DELETE RESTRICT;
  END IF;
END;
$$;

COMMENT ON COLUMN public.portfolio_snapshot.current_revision_id IS
'Immutable-версия, которая точно соответствует текущему содержимому слепка.';

UPDATE public.portfolio_snapshot AS current_snapshot
SET current_revision_id = (
  SELECT revision.revision_id
  FROM public.portfolio_snapshot_revision AS revision
  WHERE revision.snapshot_kind = current_snapshot.snapshot_kind
    AND revision.content_checksum_sha256 = current_snapshot.content_checksum_sha256
  ORDER BY revision.revision_sequence DESC
  LIMIT 1
)
WHERE current_snapshot.current_revision_id IS NULL;

CREATE OR REPLACE FUNCTION public.reject_portfolio_snapshot_revision_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  RAISE EXCEPTION
    'portfolio_snapshot_revision is immutable; append a new revision instead'
    USING ERRCODE = '55000';
END;
$$;

COMMENT ON FUNCTION public.reject_portfolio_snapshot_revision_mutation() IS
'Запрещает UPDATE и DELETE исторических версий; новые состояния добавляются INSERT-операцией.';

DROP TRIGGER IF EXISTS trg_portfolio_snapshot_revision_immutable
  ON public.portfolio_snapshot_revision;

CREATE TRIGGER trg_portfolio_snapshot_revision_immutable
BEFORE UPDATE OR DELETE ON public.portfolio_snapshot_revision
FOR EACH ROW
EXECUTE FUNCTION public.reject_portfolio_snapshot_revision_mutation();
