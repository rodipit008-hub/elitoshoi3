"""LaTeX rendering module — converts LaTeX strings to PNG images."""

import io
import logging

import matplotlib
import matplotlib.pyplot as plt

from bot.config import config

matplotlib.use("Agg")
logger = logging.getLogger(__name__)

# Color scheme
BG_COLOR = "#1E1E2E"       # Dark background
TEXT_COLOR = "#CDD6F4"     # Light text
ACCENT_COLOR = "#89B4FA"   # Blue accent
SUCCESS_COLOR = "#A6E3A1"  # Green
ERROR_COLOR = "#F38BA8"    # Red
BORDER_COLOR = "#45475A"   # Subtle border


def render_latex_to_png(
    latex_str: str,
    font_size: int | None = None,
    title: str | None = None,
    is_step: bool = False,
    step_number: int | None = None,
) -> bytes:
    """Render a LaTeX expression to a PNG image with beautiful styling.

    Returns PNG image bytes.
    """
    fs = font_size or config.font_size
    dpi = config.dpi

    fig = plt.figure(figsize=(10, 1.5))
    fig.patch.set_facecolor(BG_COLOR)

    # Build display text
    display_parts: list[str] = []
    if title:
        display_parts.append(title)
    if step_number is not None:
        prefix = f"\\textbf{{Шаг\\ {step_number}:}}\\ "
    else:
        prefix = ""

    formula = f"${prefix}{latex_str}$"

    # Render the formula
    try:
        fig.text(
            0.5, 0.5,
            formula,
            fontsize=fs,
            color=TEXT_COLOR,
            ha="center", va="center",
            usetex=False,
            math_fontfamily="cm",
        )
    except Exception:
        # Fallback: render as plain text if LaTeX fails
        fig.text(
            0.5, 0.5,
            latex_str,
            fontsize=fs - 2,
            color=TEXT_COLOR,
            ha="center", va="center",
            family="monospace",
        )

    # Tight layout
    fig.subplots_adjust(left=0.02, right=0.98, top=0.95, bottom=0.05)

    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=dpi,
        facecolor=fig.get_facecolor(),
        bbox_inches="tight", pad_inches=0.3,
    )
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


def render_steps_to_png(
    steps: list[dict],
    title: str = "Пошаговое решение",
) -> bytes:
    """Render multiple solution steps as a single tall image.

    Each step has 'description' and 'latex' keys.
    Returns PNG image bytes.
    """
    dpi = config.dpi
    n_steps = len(steps)

    # Calculate figure height dynamically
    step_height = 1.2  # height per step in inches
    header_height = 0.8
    fig_height = header_height + n_steps * step_height + 0.5

    fig = plt.figure(figsize=(12, max(fig_height, 3)))
    fig.patch.set_facecolor(BG_COLOR)

    # Title
    fig.text(
        0.5, 1 - (0.3 / fig_height),
        title,
        fontsize=config.font_size + 4,
        color=ACCENT_COLOR,
        ha="center", va="top",
        fontweight="bold",
    )

    # Divider line
    line_y = 1 - (header_height / fig_height)
    fig.add_artist(plt.Line2D(
        [0.05, 0.95], [line_y, line_y],
        color=BORDER_COLOR, linewidth=1.5,
        transform=fig.transFigure,
    ))

    # Render each step
    for i, step in enumerate(steps):
        y_pos = 1 - ((header_height + (i + 0.5) * step_height) / fig_height)
        desc = step.get("description", "")
        latex_formula = step.get("latex", "")

        # Step number + description
        step_text = f"Шаг {i + 1}: {desc}"
        fig.text(
            0.06, y_pos + 0.02,
            step_text,
            fontsize=config.font_size - 2,
            color=SUCCESS_COLOR if i == n_steps - 1 else TEXT_COLOR,
            ha="left", va="bottom",
            fontweight="bold" if i == n_steps - 1 else "normal",
        )

        # LaTeX formula
        if latex_formula:
            try:
                fig.text(
                    0.08, y_pos - 0.02,
                    f"${latex_formula}$",
                    fontsize=config.font_size,
                    color=TEXT_COLOR,
                    ha="left", va="top",
                    usetex=False,
                    math_fontfamily="cm",
                )
            except Exception:
                fig.text(
                    0.08, y_pos - 0.02,
                    latex_formula,
                    fontsize=config.font_size - 2,
                    color=TEXT_COLOR,
                    ha="left", va="top",
                    family="monospace",
                )

        # Step divider (except after last step)
        if i < n_steps - 1:
            div_y = 1 - ((header_height + (i + 1) * step_height) / fig_height)
            fig.add_artist(plt.Line2D(
                [0.05, 0.95], [div_y, div_y],
                color=BORDER_COLOR, linewidth=0.5, linestyle="--",
                transform=fig.transFigure,
            ))

    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=dpi,
        facecolor=fig.get_facecolor(),
        bbox_inches="tight", pad_inches=0.3,
    )
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


def render_verification_to_png(
    is_correct: bool,
    details: str,
    latex_check: str = "",
) -> bytes:
    """Render a verification result as a styled image."""
    dpi = config.dpi
    fig = plt.figure(figsize=(10, 2.0))
    fig.patch.set_facecolor(BG_COLOR)

    status_color = SUCCESS_COLOR if is_correct else ERROR_COLOR
    status_icon = "✓" if is_correct else "✗"
    status_text = "ВЕРНО" if is_correct else "ОШИБКА"

    # Status header
    fig.text(
        0.5, 0.78,
        f"{status_icon}  Проверка: {status_text}",
        fontsize=config.font_size + 2,
        color=status_color,
        ha="center", va="center",
        fontweight="bold",
    )

    # Details
    fig.text(
        0.5, 0.45,
        details,
        fontsize=config.font_size - 2,
        color=TEXT_COLOR,
        ha="center", va="center",
    )

    # LaTeX check if provided
    if latex_check:
        try:
            fig.text(
                0.5, 0.15,
                f"${latex_check}$",
                fontsize=config.font_size - 1,
                color=TEXT_COLOR,
                ha="center", va="center",
                usetex=False,
                math_fontfamily="cm",
            )
        except Exception:
            pass

    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=dpi,
        facecolor=fig.get_facecolor(),
        bbox_inches="tight", pad_inches=0.3,
    )
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()
