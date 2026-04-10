"""Telegram bot handlers — commands and message processing."""

import io
import logging
import traceback

from telegram import Update
from telegram.ext import ContextTypes

from bot.config import config
from bot.llm.client import LLMClient
from bot.solver.engine import execute_sympy_code
from bot.solver.verifier import verify_solution
from bot.rendering.latex_render import (
    render_latex_to_png,
    render_steps_to_png,
    render_verification_to_png,
)
from bot.rendering.graph import execute_graph_code
from bot.rendering.formatter import (
    format_text_solution,
    format_verification_text,
    format_error_message,
    format_welcome_message,
    format_help_message,
    format_examples_message,
)

logger = logging.getLogger(__name__)

# Global LLM client (initialized in main)
llm_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    """Get or create the LLM client singleton."""
    global llm_client
    if llm_client is None:
        llm_client = LLMClient()
    return llm_client


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command."""
    if update.message:
        await update.message.reply_text(
            format_welcome_message(),
            parse_mode="HTML",
        )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help command."""
    if update.message:
        await update.message.reply_text(
            format_help_message(),
            parse_mode="HTML",
        )


async def cmd_examples(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /examples command."""
    if update.message:
        await update.message.reply_text(
            format_examples_message(),
            parse_mode="HTML",
        )


async def handle_math_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Process a math problem sent by the user."""
    if not update.message or not update.message.text:
        return

    user_text = update.message.text.strip()
    if not user_text:
        return

    # Send "thinking" indicator
    thinking_msg = await update.message.reply_text(
        "🔄 <b>Анализирую задачу...</b>",
        parse_mode="HTML",
    )

    client = get_llm_client()

    try:
        # Step 1: Ask LLM to parse and solve the problem
        await thinking_msg.edit_text(
            "🧠 <b>Разбираю задачу и составляю план решения...</b>",
            parse_mode="HTML",
        )
        solution = await client.solve_math(user_text)

    except Exception as e:
        logger.error("LLM call failed: %s", traceback.format_exc())
        await thinking_msg.edit_text(
            format_error_message(f"Ошибка LLM: {e}"),
            parse_mode="HTML",
        )
        return

    try:
        await _process_solution(update, thinking_msg, client, user_text, solution)
    except Exception as e:
        logger.error("Solution processing failed: %s", traceback.format_exc())
        await thinking_msg.edit_text(
            format_error_message(str(e)),
            parse_mode="HTML",
        )


async def _process_solution(
    update: Update,
    thinking_msg,
    client: LLMClient,
    user_text: str,
    solution: dict,
) -> None:
    """Process the structured solution from the LLM."""
    msg = update.message
    if not msg:
        return

    problem_type = solution.get("problem_type", "other")
    problem_summary = solution.get("problem_summary", "")
    solution_code = solution.get("solution_code", "")
    steps = solution.get("steps", [])
    verification_code = solution.get("verification_code", "")
    graph_code = solution.get("graph_code")
    result_latex = solution.get("result_latex", "")

    # Step 2: Execute the solution code
    await thinking_msg.edit_text(
        "⚙️ <b>Вычисляю с помощью SymPy...</b>",
        parse_mode="HTML",
    )

    exec_result = execute_sympy_code(solution_code)

    # Retry if execution failed
    if not exec_result.success:
        for attempt in range(config.max_code_retries):
            logger.warning(
                "Code execution failed (attempt %d/%d): %s",
                attempt + 1,
                config.max_code_retries,
                exec_result.error,
            )
            await thinking_msg.edit_text(
                f"🔧 <b>Исправляю ошибку (попытка {attempt + 2})...</b>",
                parse_mode="HTML",
            )
            try:
                solution = await client.retry_with_error(
                    user_text, solution_code, exec_result.error
                )
                solution_code = solution.get("solution_code", "")
                steps = solution.get("steps", steps)
                verification_code = solution.get("verification_code", verification_code)
                graph_code = solution.get("graph_code", graph_code)
                result_latex = solution.get("result_latex", result_latex)
                exec_result = execute_sympy_code(solution_code)
                if exec_result.success:
                    break
            except Exception:
                continue

    if not exec_result.success:
        await thinking_msg.edit_text(
            format_error_message(
                f"Не удалось вычислить решение после {config.max_code_retries + 1} попыток.\n\n"
                f"Ошибка: {exec_result.error}"
            ),
            parse_mode="HTML",
        )
        return

    # Use computed LaTeX if we have a result
    if exec_result.latex_result and not result_latex:
        result_latex = exec_result.latex_result

    # Step 3: Send text solution header
    await thinking_msg.edit_text(
        "🎨 <b>Оформляю решение...</b>",
        parse_mode="HTML",
    )

    text_msg = format_text_solution(
        problem_summary, steps, result_latex, problem_type
    )
    await thinking_msg.edit_text(text_msg, parse_mode="HTML")

    # Step 4: Send step-by-step solution as image
    if steps:
        try:
            steps_png = render_steps_to_png(steps)
            await msg.reply_photo(
                photo=io.BytesIO(steps_png),
                caption="📋 Пошаговое решение",
            )
        except Exception as e:
            logger.error("Steps rendering failed: %s", e)

    # Step 5: Send final answer as rendered LaTeX
    if result_latex:
        try:
            answer_png = render_latex_to_png(
                result_latex,
                font_size=(config.font_size + 4),
                title="Ответ",
            )
            await msg.reply_photo(
                photo=io.BytesIO(answer_png),
                caption="✨ Финальный ответ",
            )
        except Exception as e:
            logger.error("Answer rendering failed: %s", e)
            # Fallback: send as text
            await msg.reply_text(
                f"✨ <b>Ответ:</b>\n<code>{result_latex}</code>",
                parse_mode="HTML",
            )

    # Step 6: Generate and send graph if applicable
    if graph_code:
        try:
            graph_png = execute_graph_code(graph_code)
            if graph_png:
                await msg.reply_photo(
                    photo=io.BytesIO(graph_png),
                    caption="📊 График",
                )
        except Exception as e:
            logger.error("Graph generation failed: %s", e)

    # Step 7: Verify the solution
    if verification_code:
        try:
            verification = verify_solution(verification_code)

            # Send verification as image
            verif_png = render_verification_to_png(
                verification.is_correct,
                verification.details,
                verification.latex_check,
            )
            await msg.reply_photo(
                photo=io.BytesIO(verif_png),
                caption=format_verification_text(
                    verification.is_correct,
                    verification.details,
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.error("Verification failed: %s", e)

    # Step 8: Send stdout if there was any useful output
    if exec_result.stdout and exec_result.stdout.strip():
        stdout_text = exec_result.stdout.strip()
        if len(stdout_text) > 3000:
            stdout_text = stdout_text[:3000] + "\n..."
        await msg.reply_text(
            f"📝 <b>Дополнительный вывод:</b>\n<pre>{stdout_text}</pre>",
            parse_mode="HTML",
        )
