---
apply: always
mode: all
---

# Стек и структура MiniWiki

- Используй Python 3.11.9, FastAPI и SQLite. Для интерфейса используй Jinja2 и HTMX.
- Преобразуй Markdown с помощью markdown-it-py и очищай HTML с помощью nh3.
- Используй pytest и httpx для тестов, Ruff для проверки Python-кода, Docker Compose для запуска.
- Размещай код приложения в `app/`, тесты в `tests/`, навыки в `.agents/skills/`, файлы контекста в `docs/ai/`.
- Перед добавлением зависимости запиши в `docs/ai/DECISIONS.md`, какую задачу она решает, какую альтернативу ты рассмотрел и почему выбрал эту зависимость.