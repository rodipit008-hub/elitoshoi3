"""Output formatter — builds beautiful Telegram messages with proper formatting."""

import logging

logger = logging.getLogger(__name__)


def format_text_solution(
    problem_summary: str,
    steps: list[dict],
    result_latex: str,
    problem_type: str,
) -> str:
    """Format a text-based solution message for Telegram (HTML mode).

    This is the text companion to the rendered images.
    """
    type_icons = {
        "derivative": "📐",
        "integral": "∫",
        "limit": "🎯",
        "equation": "🔢",
        "linear_system": "📊",
        "matrix": "🔲",
        "ode": "📈",
        "probability": "🎲",
        "series": "∑",
        "discrete": "🔣",
        "other": "🧮",
    }
    icon = type_icons.get(problem_type, "🧮")
    type_names = {
        "derivative": "Производная",
        "integral": "Интеграл",
        "limit": "Предел",
        "equation": "Уравнение",
        "linear_system": "Система уравнений",
        "matrix": "Матрицы",
        "ode": "Дифференциальное уравнение",
        "probability": "Теория вероятностей",
        "series": "Ряды",
        "discrete": "Дискретная математика",
        "other": "Математика",
    }
    type_name = type_names.get(problem_type, "Математика")

    lines = [
        f"{icon} <b>{type_name}</b>",
        "",
        f"<i>{_escape_html(problem_summary)}</i>",
        "",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    # Steps summary
    for i, step in enumerate(steps, 1):
        desc = step.get("description", "")
        if i == len(steps):
            lines.append(f"  <b>→ Шаг {i}:</b> {_escape_html(desc)}")
        else:
            lines.append(f"  • Шаг {i}: {_escape_html(desc)}")

    lines.extend([
        "",
        "━━━━━━━━━━━━━━━━━━━━",
    ])

    return "\n".join(lines)


def format_verification_text(is_correct: bool, details: str) -> str:
    """Format a verification result for Telegram (HTML mode)."""
    if is_correct:
        return (
            "✅ <b>Проверка пройдена</b>\n"
            f"<i>{_escape_html(details)}</i>"
        )
    return (
        "❌ <b>Проверка не пройдена</b>\n"
        f"<i>{_escape_html(details)}</i>"
    )


def format_error_message(error: str) -> str:
    """Format an error message for Telegram."""
    return (
        "⚠️ <b>Ошибка при решении</b>\n\n"
        f"<code>{_escape_html(error[:1000])}</code>\n\n"
        "Попробуйте переформулировать задачу или упростить запись."
    )


def format_welcome_message() -> str:
    """Build the /start welcome message."""
    return (
        "🧮 <b>Математический бот-решатель</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Привет! Я решаю университетские задачи по математике "
        "с пошаговым объяснением и проверкой.\n\n"
        "<b>Что я умею:</b>\n"
        "  📐 Производные и интегралы\n"
        "  🎯 Пределы и ряды\n"
        "  🔢 Уравнения и системы\n"
        "  🔲 Матрицы и линейная алгебра\n"
        "  📈 Дифференциальные уравнения\n"
        "  🎲 Теория вероятностей\n"
        "  🔣 Дискретная математика\n\n"
        "<b>Как пользоваться:</b>\n"
        "Просто отправь задачу текстом на русском или формулой LaTeX.\n\n"
        "<b>Примеры:</b>\n"
        '  • <code>Найди производную sin(x^2) + ln(x)</code>\n'
        '  • <code>Вычисли интеграл x^2 * e^x dx</code>\n'
        '  • <code>Реши систему: 2x + 3y = 7, x - y = 1</code>\n'
        '  • <code>Найди определитель матрицы [[1,2],[3,4]]</code>\n'
        '  • <code>Реши ОДУ: y\' + 2y = x</code>\n'
        '  • <code>P(X > 2) если X ~ N(0, 1)</code>\n\n'
        "<b>Команды:</b>\n"
        "  /start — Это сообщение\n"
        "  /help — Подсказки и примеры\n"
        "  /examples — Список примеров задач\n"
    )


def format_help_message() -> str:
    """Build the /help message."""
    return (
        "📖 <b>Справка</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "<b>Как формулировать задачу:</b>\n\n"
        "1️⃣ <b>На русском языке:</b>\n"
        "   <code>Найди предел (sin x)/x при x→0</code>\n\n"
        "2️⃣ <b>С LaTeX-формулами:</b>\n"
        "   <code>\\int_0^1 x^2 dx</code>\n\n"
        "3️⃣ <b>Смешанный формат:</b>\n"
        "   <code>Реши уравнение x^2 - 5x + 6 = 0</code>\n\n"
        "<b>Советы:</b>\n"
        "• Чем точнее задача — тем лучше ответ\n"
        "• Указывайте переменные, если их несколько\n"
        "• Для матриц используйте [[a,b],[c,d]]\n"
        "• Для систем перечисляйте уравнения через запятую\n"
        "• Бот автоматически строит графики, когда это уместно\n"
        "• Каждое решение проверяется на корректность\n"
    )


def format_examples_message() -> str:
    """Build the /examples message."""
    return (
        "📝 <b>Примеры задач</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "<b>Производные:</b>\n"
        "  <code>Найди производную (x^3 + 2x) * sin(x)</code>\n"
        "  <code>Вторая производная ln(x^2 + 1)</code>\n\n"
        "<b>Интегралы:</b>\n"
        "  <code>Неопределённый интеграл 1/(x^2+1) dx</code>\n"
        "  <code>Определённый интеграл от 0 до pi sin(x) dx</code>\n\n"
        "<b>Пределы:</b>\n"
        "  <code>Предел (1 + 1/n)^n при n→∞</code>\n"
        "  <code>lim x→0 (e^x - 1)/x</code>\n\n"
        "<b>Уравнения:</b>\n"
        "  <code>Реши x^3 - 6x^2 + 11x - 6 = 0</code>\n"
        "  <code>Система: x + y = 5, 2x - y = 1</code>\n\n"
        "<b>Матрицы:</b>\n"
        "  <code>Обратная матрица [[1,2],[3,4]]</code>\n"
        "  <code>Собственные значения [[2,1],[1,2]]</code>\n\n"
        "<b>Диффуры:</b>\n"
        "  <code>Реши y'' + y = 0</code>\n"
        "  <code>y' = x*y, y(0) = 1</code>\n\n"
        "<b>Теорвер:</b>\n"
        "  <code>X ~ N(5, 2), найди P(3 < X < 7)</code>\n"
        "  <code>Мат. ожидание биномиального B(10, 0.3)</code>\n"
    )


def _escape_html(text: str) -> str:
    """Escape HTML special characters for Telegram HTML mode."""
    return (
        text
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
