#!/usr/bin/env python3
import logging
import requests
import os
import json
import base64
import io
import re
import uuid
import html as html_lib
from urllib.parse import quote_plus
from collections import deque

from telegram import Update, ForceReply, InputFile, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler
from telegram.error import BadRequest

# Documents
import PyPDF2
try:
    import docx
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False

# Math rendering
import sympy as sp
from sympy.parsing.latex import parse_latex
import unicodeitplus as uplus

# Logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- Configuration ---
TEXT_GENERATION_OPENAI_URL = "https://text.pollinations.ai/openai"
IMAGE_GENERATION_BASE_URL = "https://image.pollinations.ai/prompt/"
PREFERRED_TEXT_MODEL = "o3"
FALLBACK_TEXT_MODELS = ["openai", "openai-fast", "llama", "mistral"]
DEFAULT_IMAGE_MODEL = "flux"

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
if not TELEGRAM_BOT_TOKEN:
    logger.warning("TELEGRAM_BOT_TOKEN environment variable not set. The bot will not run until it's provided.")

MAX_HISTORY_MESSAGES = 8
MAX_DOCUMENTS = 20
MAX_DOCUMENT_SIZE = 1024 * 1024 * 5  # 5MB
TELEGRAM_MAX_MESSAGE_LENGTH = 4096

ANSWER_FORMAT_BRIEF = "brief"
ANSWER_FORMAT_DETAILED = "detailed"

SUPPORTED_DOCUMENT_TYPES = [
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/msword',
    'text/plain',
    'application/rtf',
    'text/markdown',
]

# --- Math detection regex ---
DISPLAY_MATH_RE = re.compile(
    r'(?s)(?<!\\)\$\$(.+?)(?<!\\)\$\$|\\\[(.+?)\\\]|\\begin\{(equation\*?|align\*?|gather\*?)\}(.+?)\\end\{\1\}'
)
INLINE_MATH_RE = re.compile(r'(?<!\\)\$(.+?)(?<!\\)\$|\\\((.+?)\\\)')

# --- HTML helpers ---

def html_escape(text: str) -> str:
    return html_lib.escape(text or "", quote=False)


def build_bold(text: str) -> str:
    return f"<b>{html_escape(text)}</b>"


def build_italic(text: str) -> str:
    return f"<i>{html_escape(text)}</i>"


def build_code_inline(text: str) -> str:
    return f"<code>{html_escape(text)}</code>"


def build_code_block(text: str) -> str:
    return f"<pre><code>{html_escape(text)}</code></pre>"


# --- Math conversion ---

def latex_to_pretty_block(latex_src: str) -> str:
    clean = latex_src.replace(r'\\,', ' ').replace(r'\\!', ' ').strip()
    # Normalize matrix-like environments to pmatrix for better parser support
    clean = re.sub(r'\\begin\{(bmatrix|Bmatrix|vmatrix|Vmatrix|matrix|smallmatrix)\}', r'\\begin{pmatrix}', clean)
    clean = re.sub(r'\\end\{(bmatrix|Bmatrix|vmatrix|Vmatrix|matrix|smallmatrix)\}', r'\\end{pmatrix}', clean)
    try:
        expr = parse_latex(clean)
        pretty = sp.pretty(expr, use_unicode=True, num_columns=100)
        return build_code_block(pretty)
    except Exception:
        # Fallback to unicode conversion; guard errors
        try:
            uplus_input = re.sub(r'&', ' ', clean)
            return build_code_block(uplus.replace(uplus_input))
        except Exception:
            simple = re.sub(r'\\,|\\!', ' ', latex_src)
            simple = re.sub(r'&', ' ', simple)
            return build_code_block(simple)


def latex_to_inline_unicode(latex_src: str) -> str:
    # Normalize matrix-like envs which don't make sense inline
    clean = re.sub(r'\\begin\{(bmatrix|Bmatrix|vmatrix|Vmatrix|matrix|smallmatrix)\}[\s\S]*?\\end\{\1\}', '[матрица]', latex_src)
    try:
        expr = parse_latex(clean)
        latex_repr = sp.latex(expr)
        u = uplus.replace(latex_repr)
        return build_code_inline(u)
    except Exception:
        try:
            return build_code_inline(uplus.replace(clean))
        except Exception:
            # Minimal manual fallbacks for common constructs
            s = clean
            s = re.sub(r'\\frac\{([^{}]+)\}\{([^{}]+)\}', lambda m: f"{m.group(1)}⁄{m.group(2)}", s)
            s = re.sub(r'\\sqrt\{([^{}]+)\}', lambda m: f"√({m.group(1)})", s)
            s = re.sub(r'\\int_\{([^{}]+)\}\^\{([^{}]+)\}', lambda m: f"∫_{m.group(1)}^{m.group(2)}", s)
            return build_code_inline(s)


def render_math_to_html(text: str) -> str:
    # Convert display math first
    blocks: list[str] = []

    def _replace_display(m: re.Match) -> str:
        src = next((g for g in m.groups() if g), None)
        if not src:
            return m.group(0)
        block = latex_to_pretty_block(src)
        key = f"__FORMULA_BLOCK_{len(blocks)}__"
        blocks.append(block)
        return key

    text = DISPLAY_MATH_RE.sub(_replace_display, text)

    def _replace_inline(m: re.Match) -> str:
        src = next((g for g in m.groups() if g), None)
        if not src:
            return m.group(0)
        return latex_to_inline_unicode(src)

    text = INLINE_MATH_RE.sub(_replace_inline, text)

    # Escape remaining plain text and restore blocks
    # Split by placeholders to keep order
    parts = re.split(r'(__FORMULA_BLOCK_\d+__)', text)
    out_parts: list[str] = []
    for part in parts:
        if part.startswith("__FORMULA_BLOCK_") and part.endswith("__"):
            idx = int(part[len("__FORMULA_BLOCK_"):-2])
            out_parts.append(blocks[idx])
        else:
            out_parts.append(html_escape(part))
    return ''.join(out_parts)


# Add: postprocessing helpers for Markdown and bare LaTeX outside code blocks
CODEBLOCK_RE = re.compile(r'(<pre><code>[\s\S]*?</code></pre>)')


def _convert_bare_latex_shortcuts(seg: str) -> str:
    # inline \frac, \sqrt, definite integral when not in $...$
    seg = re.sub(r'\\frac\{([^{}]+)\}\{([^{}]+)\}', lambda m: build_code_inline(f"{m.group(1)}⁄{m.group(2)}"), seg)
    seg = re.sub(r'\\sqrt\{([^{}]+)\}', lambda m: build_code_inline(f"√({m.group(1)})"), seg)
    seg = re.sub(r'\\int_\{([^{}]+)\}\^\{([^{}]+)\}', lambda m: build_code_inline(f"∫_{m.group(1)}^{m.group(2)}"), seg)
    return seg


def _apply_basic_markdown(seg: str) -> str:
    # Headings (# .. ###### ..) -> bold line with extra spacing
    seg = re.sub(r'(?m)^\s{0,3}#{1,6}\s+(.+)$', lambda m: f"\n<b>{m.group(1)}</b>\n\n", seg)
    # Bold **text** and __text__
    seg = re.sub(r'\*\*(.+?)\*\*', lambda m: f"<b>{m.group(1)}</b>", seg)
    seg = re.sub(r'__(.+?)__', lambda m: f"<b>{m.group(1)}</b>", seg)
    # Inline code `code`
    seg = re.sub(r'`([^`]+)`', lambda m: build_code_inline(m.group(1)), seg)
    # Italic *text* (simple, non-greedy)
    seg = re.sub(r'(?<!\*)\*([^*]+?)\*(?!\*)', lambda m: f"<i>{m.group(1)}</i>", seg)
    # Bullet lists -> dot bullets with blank line before each item
    seg = re.sub(r'(?m)^\s*[-*]\s+', '\n• ', seg)
    # Horizontal rule '---' -> blank line
    seg = re.sub(r'(?m)^-{3,}\s*$', '\n', seg)
    # Strip leftover markdown artifacts
    return seg


def postprocess_html_text(html_text: str) -> str:
    tokens = CODEBLOCK_RE.split(html_text)
    out: list[str] = []
    for t in tokens:
        if not t:
            continue
        if CODEBLOCK_RE.fullmatch(t):
            out.append(t)
        else:
            seg = _convert_bare_latex_shortcuts(t)
            seg = _apply_basic_markdown(seg)
            out.append(seg)
    return ''.join(out)


# --- Robust HTML splitting ---


def split_html_message(html_text: str, max_len: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    if len(html_text) <= max_len:
        return [html_text]

    tokens = CODEBLOCK_RE.split(html_text)
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0

    def flush():
        nonlocal cur, cur_len
        if cur:
            chunks.append(''.join(cur))
            cur = []
            cur_len = 0

    def push(seg: str):
        nonlocal cur, cur_len
        if not seg:
            return
        if cur_len + len(seg) > max_len:
            flush()
            if len(seg) > max_len:
                # Need to split this segment
                if seg.startswith('<pre><code>') and seg.endswith('</code></pre>'):
                    inner = seg[len('<pre><code>'):-len('</code></pre>')]
                    lines = inner.splitlines(True)
                    buf = '<pre><code>'
                    for ln in lines:
                        if len(buf) + len(ln) + len('</code></pre>') > max_len:
                            buf += '</code></pre>'
                            chunks.append(buf)
                            buf = '<pre><code>'
                        buf += ln
                    buf += '</code></pre>'
                    chunks.append(buf)
                else:
                    # Plain text: split on paragraphs or spaces
                    paras = re.split(r'(\n\n+)', seg)
                    tmp = ''
                    for p in paras:
                        if len(tmp) + len(p) > max_len:
                            if tmp:
                                chunks.append(tmp)
                                tmp = ''
                            if len(p) > max_len:
                                # force split by words
                                words = re.split(r'(\s+)', p)
                                line = ''
                                for w in words:
                                    if len(line) + len(w) > max_len:
                                        if line:
                                            chunks.append(line)
                                            line = ''
                                        # very long token
                                        while len(w) > max_len:
                                            chunks.append(w[:max_len])
                                            w = w[max_len:]
                                        line = w
                                    else:
                                        line += w
                                if line:
                                    chunks.append(line)
                                    line = ''
                            else:
                                tmp = p
                        else:
                            tmp += p
                    if tmp:
                        chunks.append(tmp)
                return
        cur.append(seg)
        cur_len += len(seg)

    for t in tokens:
        if not t:
            continue
        if CODEBLOCK_RE.fullmatch(t):
            # atomic code block
            push(t)
        else:
            # text; try to split by paragraphs to better boundaries
            paras = re.split(r'(\n\n+)', t)
            for p in paras:
                if not p:
                    continue
                push(p)

    flush()
    return chunks


async def send_html_message(bot, chat_id: int, html_text: str) -> None:
    parts = split_html_message(html_text, TELEGRAM_MAX_MESSAGE_LENGTH)
    for i, part in enumerate(parts):
        try:
            await bot.send_message(chat_id=chat_id, text=part, parse_mode=ParseMode.HTML)
        except BadRequest as e:
            logger.error(f"Error sending HTML message part {i+1}/{len(parts)}: {e}")
            # Fallback: strip tags and send plain
            plain = re.sub(r'<[^>]+>', '', part)
            try:
                await bot.send_message(chat_id=chat_id, text=plain)
            except Exception as e2:
                logger.error(f"Fallback send failed: {e2}")


# --- Pollinations API ---

def remove_advertising(text: str) -> str:
    lines = text.split('\n')
    cleaned_lines = []
    for line in lines:
        if any(keyword in line.lower() for keyword in ['pollinations', 'talkpal', 'openai', 'gpt', 'ai-решений', 'узнать больше', 'http://', 'https://', 'www.']):
            continue
        cleaned_lines.append(line)
    cleaned_text = '\n'.join(cleaned_lines)
    cleaned_text = re.sub(r'---\s*\n.*?(узнать больше|больше информации|решайте задачи|с помощью ai).*?(\(https?://.*?\))?', '', cleaned_text, flags=re.IGNORECASE | re.DOTALL)
    return cleaned_text


async def generate_text_from_pollinations(
    current_prompt_text: str,
    current_image_base64: str | None = None,
    current_image_mime_type: str | None = None,
    history_messages: list | None = None,
    answer_format: str = ANSWER_FORMAT_DETAILED,
    documents: list | None = None,
    quotes: list | None = None,
    allow_inference: bool = True,
):
    models_to_try = [PREFERRED_TEXT_MODEL]
    
    def _should_use_latex(s: str) -> bool:
        return bool(re.search(r'(\\(frac|sqrt|int|sum|prod|begin\{|\[|\())|[∑∏√∫≈≠≤≥^_]', s))
    
    format_instruction = []
    if documents:
        doc_note = "Ниже приведены точные цитаты из документов. Сначала используй их как источники, затем добавь свои рассуждения."
        format_instruction.append(doc_note)
    if answer_format == ANSWER_FORMAT_BRIEF:
        format_instruction.append("Дай краткий, структурированный ответ без лишней разметки.")
    else:
        format_instruction.append("Дай подробный, структурированный ответ с шагами.")
    
    if _should_use_latex(current_prompt_text):
        format_instruction.append("Если встречаются математические выражения, оформляй их LaTeX: простые — в $...$, сложные — в $$...$$ или \\[...\\]. Не упоминай, что используешь LaTeX — просто оформляй формулы. Для обычного текста используй простой язык без LaTeX.")
    else:
        format_instruction.append("Отвечай обычным текстом без LaTeX, кроме случаев, когда это явно уместно.")
    
    if quotes:
        quotes_text = '\n\n'.join([f"[ЦИТАТА] {q['context']}" for q in quotes])
        format_instruction.append("Вот цитаты:\n" + quotes_text)
    
    enhanced_prompt = '\n\n'.join(format_instruction) + '\n\nВопрос: ' + current_prompt_text
    
    current_user_content_parts = [{"type": "text", "text": enhanced_prompt}]
    if current_image_base64 and current_image_mime_type:
        current_user_content_parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{current_image_mime_type};base64,{current_image_base64}"}
        })
    
    current_api_message = {"role": "user", "content": current_user_content_parts}
    api_payload_messages = (history_messages if history_messages else []) + [current_api_message]
    
    for model_name in models_to_try:
        try:
            payload = {"model": model_name, "messages": api_payload_messages}
            response = requests.post(TEXT_GENERATION_OPENAI_URL, json=payload, headers={"Content-Type": "application/json"}, timeout=180)
            if response.status_code == 402:
                logger.error("Pollinations вернул 402 Payment Required для выбранной модели. Проверьте доступ и биллинг на стороне сервиса.")
                return None, None, "Сервис модели временно недоступен: требуется оплата (402). Обратитесь к администратору сервиса."
            response.raise_for_status()
            api_response = response.json()
            if api_response.get("choices"):
                content = api_response["choices"][0].get("message", {}).get("content")
                if content:
                    content = remove_advertising(content)
                    return content, model_name, None
            logger.warning(f"Unexpected response from model {model_name}: {api_response}")
        except requests.exceptions.RequestException as req_err:
            logger.error(f"Request error with model {model_name}: {req_err}")
        except json.JSONDecodeError as json_err:
            logger.error(f"JSON decode error from model {model_name}: {json_err}")
        except Exception as e:
            logger.error(f"Unexpected error with model {model_name}: {e}")
    return None, None, "Сервисы генерации текста временно недоступны. Попробуйте позже."


async def generate_image_from_pollinations(prompt_text: str, image_model: str = DEFAULT_IMAGE_MODEL):
    encoded_prompt = quote_plus(prompt_text)
    url = f"{IMAGE_GENERATION_BASE_URL}{encoded_prompt}?model={image_model}"
    logger.info(f"Generating image with model {image_model}: {url}")
    try:
        response = requests.get(url, timeout=180)
        response.raise_for_status()
        if response.content:
            return response.content, None
        return None, "Пустой ответ генерации изображения."
    except requests.exceptions.RequestException as req_err:
        logger.error(f"Image generation error: {req_err}")
        return None, f"Ошибка сети: {req_err}"
    except Exception as e:
        logger.error(f"Unexpected image error: {e}")
        return None, f"Неожиданная ошибка: {e}"


# --- Documents ---

def extract_text_from_pdf(file_bytes: bytes) -> str:
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
        text = ""
        for page in pdf_reader.pages:
            try:
                text += (page.extract_text() or '') + "\n\n"
            except Exception:
                continue
        return text.strip() or "Не удалось извлечь текст из PDF файла."
    except Exception as e:
        logger.error(f"PDF extract error: {e}")
        return f"Ошибка при обработке PDF файла: {str(e)}"


def extract_text_from_docx(file_bytes: bytes) -> str:
    if not DOCX_AVAILABLE:
        return "Обработка DOCX не поддерживается (python-docx не установлен)."
    try:
        d = docx.Document(io.BytesIO(file_bytes))
        parts = [para.text for para in d.paragraphs]
        return "\n".join(parts).strip() or "Не удалось извлечь текст из DOCX файла."
    except Exception as e:
        logger.error(f"DOCX extract error: {e}")
        return f"Ошибка при обработке DOCX файла: {str(e)}"


def extract_text_from_txt(file_bytes: bytes) -> str:
    try:
        return file_bytes.decode('utf-8', errors='replace').strip() or "Файл пуст."
    except Exception as e:
        logger.error(f"TXT extract error: {e}")
        return f"Ошибка при обработке текстового файла: {str(e)}"


# --- Quote search ---

def tokenize(text: str) -> list[str]:
    return re.findall(r"[\w\d]+", text.lower(), flags=re.UNICODE)


def find_relevant_quotes(documents: list, query: str, max_quotes: int = 5, max_snippet_len: int = 300) -> list[dict]:
    query_tokens = [t for t in tokenize(query) if len(t) > 2]
    if not query_tokens:
        return []
    results = []
    for doc in documents:
        content = doc.get("content", "")
        paragraphs = re.split(r"\n\s*\n", content)
        for para in paragraphs:
            score = sum(para.lower().count(tok) for tok in query_tokens)
            if score <= 0:
                continue
            snippet = para.strip()
            if len(snippet) > max_snippet_len:
                # cut around first match
                first_pos = min([snippet.lower().find(tok) for tok in query_tokens if tok in snippet.lower()] or [0])
                start = max(0, first_pos - max_snippet_len // 2)
                end = min(len(snippet), start + max_snippet_len)
                snippet = snippet[start:end]
                # try expand to sentence boundaries
                left = snippet.find('.')
                right = snippet.rfind('.')
                if left > 0:
                    snippet = snippet[left+1:]
                if right > 0 and right < len(snippet)-1:
                    snippet = snippet[:right+1]
            results.append({
                "doc_name": doc.get("name", "Документ"),
                "context": snippet,
                "score": score,
            })
    results.sort(key=lambda x: -x["score"])
    top = results[:max_quotes]
    # Deduplicate similar quotes
    deduped = []
    seen = set()
    for r in top:
        key = (r["doc_name"], r["context"][:100])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    return deduped


# --- Sending combined response ---
async def send_combined_response(
    chat_id: int,
    answer_text: str | None,
    model_used: str | None,
    error_message: str | None,
    bot,
    answer_format: str,
    quotes: list[dict] | None = None,
):
    if error_message:
        msg = build_bold("Произошла ошибка:") + f"\n{html_escape(error_message)}"
        await send_html_message(bot, chat_id, msg)
        return

    if not answer_text:
        msg = html_escape("Извините, не удалось сгенерировать ответ. Пожалуйста, попробуйте еще раз.")
        await send_html_message(bot, chat_id, msg)
        return

    parts: list[str] = []

    if quotes:
        parts.append(build_bold("Найденные цитаты из документов:"))
        for q in quotes:
            quote_text = q.get("context", "").strip()
            doc_name = q.get("doc_name", "Документ")
            # exact citation in bold
            parts.append(f"{build_bold('«' + quote_text + '»')} — {build_italic(doc_name)}")
        parts.append("\n")

    if model_used:
        parts.append(build_italic(f"Ответ сгенерирован моделью: {model_used}"))

    # Render math to pretty HTML, then postprocess Markdown
    rendered_answer = render_math_to_html(answer_text)
    polished_answer = postprocess_html_text(rendered_answer)
    parts.append("\n" + polished_answer)

    html_msg = "\n\n".join(parts)
    await send_html_message(bot, chat_id, html_msg)


# --- Bot Handlers ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.setdefault('history', deque(maxlen=MAX_HISTORY_MESSAGES))
    context.user_data.setdefault('documents', [])
    try:
        await update.message.reply_text(
            "Привет! Задавайте вопросы. Можете прислать документы (PDF/DOCX/TXT). Формулы поддерживаются: используйте LaTeX ($...$, $$...$$).",
            reply_markup=ForceReply(selective=True),
        )
    except BadRequest as e:
        logger.error(f"/start error: {e}")
        await update.message.reply_text("Привет! Я готов помочь.")


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_prompt = update.message.text or ""
    if not user_prompt.strip():
        await update.message.reply_text("Пожалуйста, отправьте непустой текстовый запрос.")
        return

    documents = context.user_data.get('documents', [])

    keyboard = [[
        InlineKeyboardButton("Кратко", callback_data=f"fmt_b_{update.message.message_id}"),
        InlineKeyboardButton("Подробно", callback_data=f"fmt_d_{update.message.message_id}"),
    ]]
    reply_markup = InlineKeyboardMarkup(keyboard)

    context.user_data['pending_prompt'] = user_prompt
    context.user_data['pending_has_docs'] = bool(documents)

    await update.message.reply_text("Как вы хотите получить ответ?", reply_markup=reply_markup)


async def handle_format_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    parts = query.data.split('_')
    if len(parts) < 3 or parts[0] != "fmt":
        await query.edit_message_text("Произошла ошибка. Пожалуйста, попробуйте снова.")
        return

    selected_format = ANSWER_FORMAT_BRIEF if parts[1] == "b" else ANSWER_FORMAT_DETAILED
    user_prompt = context.user_data.get('pending_prompt')
    if not user_prompt:
        await query.edit_message_text("Не удалось найти ваш запрос. Пожалуйста, попробуйте снова.")
        return

    await query.edit_message_text(f"Генерирую ответ в {'кратком' if selected_format==ANSWER_FORMAT_BRIEF else 'подробном'} формате...")

    history_deque = context.user_data.setdefault('history', deque(maxlen=MAX_HISTORY_MESSAGES))

    documents = context.user_data.get('documents', [])
    quotes = find_relevant_quotes(documents, user_prompt, max_quotes=5) if documents else []

    generated_text, model_used, error_message = await generate_text_from_pollinations(
        current_prompt_text=user_prompt,
        history_messages=list(history_deque),
        answer_format=selected_format,
        documents=documents if documents else None,
        quotes=quotes,
        allow_inference=True,
    )

    await send_combined_response(query.message.chat_id, generated_text, model_used, error_message, context.bot, selected_format, quotes)

    if not error_message and generated_text:
        history_deque.append({"role": "user", "content": [{"type": "text", "text": user_prompt}]})
        history_deque.append({"role": "assistant", "content": [{"type": "text", "text": generated_text}]})


async def handle_photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message.caption:
        await update.message.reply_text("Пожалуйста, добавьте описание/вопрос к фотографии в подписи.")
        return

    user_prompt = update.message.caption
    photo_file = await update.message.photo[-1].get_file()
    photo_bytes = await photo_file.download_as_bytearray()
    mime_type = "image/jpeg"
    photo_base64 = base64.b64encode(photo_bytes).decode('utf-8')

    keyboard = [[
        InlineKeyboardButton("Кратко", callback_data=f"img_b_{update.message.message_id}"),
        InlineKeyboardButton("Подробно", callback_data=f"img_d_{update.message.message_id}"),
    ]]
    reply_markup = InlineKeyboardMarkup(keyboard)

    context.user_data['pending_image_prompt'] = user_prompt
    context.user_data['pending_image_base64'] = photo_base64
    context.user_data['pending_image_mime_type'] = mime_type

    await update.message.reply_text("Как вы хотите получить ответ по изображению?", reply_markup=reply_markup)


async def handle_photo_format_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    parts = query.data.split('_')
    if len(parts) < 3 or parts[0] != "img":
        await query.edit_message_text("Произошла ошибка. Пожалуйста, попробуйте снова.")
        return

    selected_format = ANSWER_FORMAT_BRIEF if parts[1] == "b" else ANSWER_FORMAT_DETAILED

    user_prompt = context.user_data.get('pending_image_prompt')
    photo_base64 = context.user_data.get('pending_image_base64')
    mime_type = context.user_data.get('pending_image_mime_type')

    if not user_prompt or not photo_base64 or not mime_type:
        await query.edit_message_text("Не удалось найти данные изображения. Пожалуйста, попробуйте снова.")
        return

    await query.edit_message_text(f"Анализирую изображение и генерирую ответ в {'кратком' if selected_format==ANSWER_FORMAT_BRIEF else 'подробном'} формате...")

    history_deque = context.user_data.setdefault('history', deque(maxlen=MAX_HISTORY_MESSAGES))

    generated_text, model_used, error_message = await generate_text_from_pollinations(
        current_prompt_text=user_prompt,
        current_image_base64=photo_base64,
        current_image_mime_type=mime_type,
        history_messages=list(history_deque),
        answer_format=selected_format,
        allow_inference=True,
    )

    await send_combined_response(query.message.chat_id, generated_text, model_used, error_message, context.bot, selected_format, quotes=None)


async def handle_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Я помогу с вопросами и задачами. Поддерживаю формулы (LaTeX), изображения и документы.\n\n"
        "Команды:\n"
        "/start — начать\n"
        "/help — помощь\n"
        "/image — сгенерировать изображение по описанию\n"
        "/listdocs — список документов\n"
        "/cleardocs — удалить все документы\n"
        "/memory — информация о памяти\n"
    )
    await update.message.reply_text(text)


async def handle_image_generation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text("Пожалуйста, укажите описание после /image. Пример: /image красивый закат над океаном")
        return

    prompt = ' '.join(args)
    status_message = await update.message.reply_text(f"Генерирую изображение по запросу: '{prompt}'...")

    image_bytes, error_message = await generate_image_from_pollinations(prompt)

    if error_message:
        await status_message.edit_text(f"Ошибка при генерации изображения: {error_message}")
        return
    if not image_bytes:
        await status_message.edit_text("Не удалось сгенерировать изображение. Пожалуйста, попробуйте другой запрос.")
        return

    await context.bot.send_photo(
        chat_id=update.effective_chat.id,
        photo=InputFile(io.BytesIO(image_bytes), filename="generated_image.jpg"),
        caption=f"Изображение по запросу: '{prompt}'"
    )
    await status_message.delete()


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    document = update.message.document
    file_name = document.file_name
    mime_type = document.mime_type

    if mime_type not in SUPPORTED_DOCUMENT_TYPES:
        await update.message.reply_text("Тип файла не поддерживается. Допустимо: PDF, DOCX, DOC, TXT, RTF, MD.")
        return

    documents = context.user_data.get('documents', [])
    if len(documents) >= MAX_DOCUMENTS:
        await update.message.reply_text(f"Достигнут лимит документов ({MAX_DOCUMENTS}). Удалите лишние через /listdocs.")
        return

    status_message = await update.message.reply_text(f"Обрабатываю документ '{file_name}'...")

    file = await context.bot.get_file(document.file_id)
    file_bytes = await file.download_as_bytearray()

    if len(file_bytes) > MAX_DOCUMENT_SIZE:
        await status_message.edit_text("Файл слишком большой. Пожалуйста, загрузите меньший файл (до 5 МБ).")
        return

    if mime_type == 'application/pdf':
        extracted_text = extract_text_from_pdf(file_bytes)
    elif mime_type in ['application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/msword']:
        extracted_text = extract_text_from_docx(file_bytes)
    else:
        extracted_text = extract_text_from_txt(file_bytes)

    doc_id = str(uuid.uuid4())
    documents.append({
        "id": doc_id,
        "name": file_name,
        "content": extracted_text,
        "mime_type": mime_type
    })
    context.user_data['documents'] = documents

    text_size_kb = len(extracted_text.encode('utf-8', errors='ignore')) / 1024

    keyboard = [[InlineKeyboardButton("Удалить документ", callback_data=f"del_{doc_id[:8]}")]]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await status_message.edit_text(
        f"Документ обработан\nНазвание: {file_name}\nРазмер текста: {text_size_kb:.1f} КБ\nВсего документов: {len(documents)} из {MAX_DOCUMENTS}\n\nТеперь задайте вопрос по его содержимому.",
        reply_markup=reply_markup,
    )


async def handle_delete_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    parts = query.data.split('_')
    if len(parts) < 2 or parts[0] != "del":
        await query.edit_message_text("Произошла ошибка. Пожалуйста, попробуйте снова.")
        return

    doc_id_prefix = parts[1]
    documents = context.user_data.get('documents', [])

    doc_index = None
    doc_name = None
    for i, doc in enumerate(documents):
        if doc["id"].startswith(doc_id_prefix):
            doc_index = i
            doc_name = doc.get("name", "Документ")
            break

    if doc_index is not None:
        documents.pop(doc_index)
        context.user_data['documents'] = documents
        await query.edit_message_text(f"Документ '{doc_name}' удалён. Используйте /listdocs для просмотра оставшихся.")
    else:
        await query.edit_message_text("Документ не найден. Возможно, он уже был удалён.")


async def handle_delete_all_documents(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    context.user_data['documents'] = []
    await query.edit_message_text("Все документы удалены из памяти. Обычный режим ответа включён.")


async def handle_list_documents(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    documents = context.user_data.get('documents', [])
    if not documents:
        await update.message.reply_text("Нет загруженных документов. Пришлите файл (PDF/DOCX/TXT).")
        return

    lines = ["Загруженные документы:\n"]
    for i, doc in enumerate(documents, 1):
        size_kb = len(doc.get("content", "").encode('utf-8', errors='ignore')) / 1024
        lines.append(f"{i}. {doc.get('name', 'Документ')} ({size_kb:.1f} КБ)")
    lines.append(f"\nВсего документов: {len(documents)} из {MAX_DOCUMENTS}")

    keyboard = []
    for doc in documents:
        keyboard.append([InlineKeyboardButton(f"Удалить {doc.get('name','Документ')}", callback_data=f"del_{doc['id'][:8]}")])
    keyboard.append([InlineKeyboardButton("Удалить все", callback_data="del_all")])

    await update.message.reply_text('\n'.join(lines), reply_markup=InlineKeyboardMarkup(keyboard))


async def handle_memory_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    documents = context.user_data.get('documents', [])
    total_docs = len(documents)
    total_size = sum(len(doc.get("content", "").encode('utf-8', errors='ignore')) for doc in documents)
    total_size_kb = total_size / 1024
    total_size_mb = total_size_kb / 1024

    max_docs_limit = MAX_DOCUMENTS
    max_size_limit_mb = MAX_DOCUMENT_SIZE / (1024 * 1024)

    text = (
        "Информация о памяти:\n\n"
        f"Документов: {total_docs} из {max_docs_limit}\n"
        f"Суммарный размер: {total_size_kb:.1f} КБ ({total_size_mb:.2f} МБ)\n"
        f"Макс. размер одного файла: {max_size_limit_mb:.1f} МБ\n"
    )
    await update.message.reply_text(text)


def main() -> None:
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", handle_help))
    application.add_handler(CommandHandler("image", handle_image_generation))
    application.add_handler(CommandHandler("cleardocs", handle_delete_all_documents))
    application.add_handler(CommandHandler("listdocs", handle_list_documents))
    application.add_handler(CommandHandler("memory", handle_memory_info))

    application.add_handler(CallbackQueryHandler(handle_format_selection, pattern="^fmt_"))
    application.add_handler(CallbackQueryHandler(handle_photo_format_selection, pattern="^img_"))
    application.add_handler(CallbackQueryHandler(handle_delete_document, pattern="^del_[^a]"))
    application.add_handler(CallbackQueryHandler(handle_delete_all_documents, pattern="^del_all$"))

    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo_message))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    application.run_polling()


if __name__ == "__main__":
    main()