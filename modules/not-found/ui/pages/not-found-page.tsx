import React, { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import type { LocaleCode } from "@portfolio/shared-types";

/** Стабильный статический путь позволяет показать 404 даже при недоступном backend API. */
const CRYING_AVATAR_PATH = "/media/crying-man.svg";

/** Локализованный текст и подписи действий страницы неизвестного маршрута. */
interface NotFoundPageCopy {
  eyebrow: string;
  title: string;
  description: string;
  navigationLabel: string;
  homeAction: string;
  projectsAction: string;
}

/** Поддерживаемые русская и английская версии сообщения об ошибке маршрутизации. */
const NOT_FOUND_PAGE_COPY: Record<LocaleCode, NotFoundPageCopy> = {
  ru: {
    eyebrow: "Ошибка 404",
    title: "Такой страницы нет",
    description: "Похоже, адрес изменился или страница никогда не существовала. Можно вернуться на главную или посмотреть проекты.",
    navigationLabel: "Навигация со страницы 404",
    homeAction: "На главную",
    projectsAction: "Смотреть проекты",
  },
  en: {
    eyebrow: "Error 404",
    title: "This page does not exist",
    description: "The address may have changed, or the page may never have existed. Return home or continue to the projects.",
    navigationLabel: "Navigation from the 404 page",
    homeAction: "Return home",
    projectsAction: "View projects",
  },
};

/** Входные данные визуальной страницы неизвестного маршрута. */
export interface NotFoundPageProps {
  localeCode: LocaleCode;
  /** Не переносит фокус за открытую модальную поверхность приложения. */
  focusHeading?: boolean;
}

/**
 * Локализованная страница для неизвестного публичного маршрута.
 *
 * Декоративные эффекты полностью управляются выбранной темой через CSS. Заголовок
 * получает фокус после клиентского перехода, чтобы пользователь экранного диктора
 * сразу узнал, что запрошенный адрес не существует.
 */
export function NotFoundPage({ localeCode, focusHeading = true }: NotFoundPageProps) {
  const titleRef = useRef<HTMLHeadingElement>(null);
  const localizedCopy = NOT_FOUND_PAGE_COPY[localeCode];

  useEffect(() => {
    if (focusHeading) {
      titleRef.current?.focus();
    }
  }, [focusHeading]);

  return (
    <section className="not-found-page" aria-labelledby="not-found-title">
      <div className="not-found-page__professional-ruins" aria-hidden="true">
        <span className="not-found-page__cracks" />
        <span className="not-found-page__debris not-found-page__debris--one" />
        <span className="not-found-page__debris not-found-page__debris--two" />
        <span className="not-found-page__debris not-found-page__debris--three" />
        <span className="not-found-page__debris not-found-page__debris--four" />
        <span className="not-found-page__debris not-found-page__debris--five" />
        <span className="not-found-page__debris not-found-page__debris--six" />
      </div>

      <div className="not-found-page__papyrus-weather" aria-hidden="true">
        <span className="not-found-page__dust" />
        <span className="not-found-page__rain" />
      </div>

      <span className="not-found-page__code" aria-hidden="true">404</span>

      <div className="not-found-page__panel">
        <div className="not-found-page__avatar" aria-hidden="true">
          <img
            className="not-found-page__avatar-image"
            src={CRYING_AVATAR_PATH}
            alt=""
            width="160"
            height="160"
            decoding="async"
            draggable="false"
          />
          <span className="not-found-page__tear not-found-page__tear--left" />
          <span className="not-found-page__tear not-found-page__tear--right" />
        </div>

        <div className="not-found-page__content">
          <p className="not-found-page__eyebrow">{localizedCopy.eyebrow}</p>
          <h1
            ref={titleRef}
            id="not-found-title"
            className="not-found-page__title"
            tabIndex={-1}
          >
            {localizedCopy.title}
          </h1>
          <p className="not-found-page__description">{localizedCopy.description}</p>

          <nav className="not-found-page__actions" aria-label={localizedCopy.navigationLabel}>
            <Link className="not-found-page__action not-found-page__action--primary" to="/">
              {localizedCopy.homeAction}
            </Link>
            <Link className="not-found-page__action" to="/projects">
              {localizedCopy.projectsAction}
            </Link>
          </nav>
        </div>
      </div>
    </section>
  );
}
