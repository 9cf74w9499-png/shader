from concurrent.futures import ThreadPoolExecutor
import os
import re
import uuid
import matplotlib.pyplot as plt
import pdfplumber
import telebot
from fpdf import FPDF
from google import genai

try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    HAS_ARABIC_SHAPER = True
except ImportError:
    HAS_ARABIC_SHAPER = False

BOT_TOKEN = os.getenv("BOT_TOKEN", "9167076015:AAHbbes7kg9t8MzH1qqHfxI1UKOnX7np1EU")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_CHUNKS_FOR_AI = 6

bot = telebot.TeleBot(BOT_TOKEN, threaded=True, num_threads=8)
executor = ThreadPoolExecutor(max_workers=4)
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

UPLOAD_DIR = "downloads"
OUTPUT_DIR = "outputs"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

# مسارات محتملة للخط في أنظمة لينكس (مثل Render) أو المجلد المحلي
POSSIBLE_FONT_PATHS = [
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
]

POSSIBLE_BOLD_PATHS = [
    "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
]


def find_font_path(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return None


FONT_REGULAR = find_font_path(POSSIBLE_FONT_PATHS)
FONT_BOLD = find_font_path(POSSIBLE_BOLD_PATHS)


def reshape_ar(text: str) -> str:
    if not text:
        return ""
    if HAS_ARABIC_SHAPER:
        try:
            return get_display(arabic_reshaper.reshape(text))
        except Exception:
            return text
    return text


def split_text_chunks(text: str, chunk_size: int = 4500) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            split_pos = text.rfind("\n", start, end)
            if split_pos == -1 or split_pos <= start + int(chunk_size * 0.5):
                split_pos = text.rfind(" ", start, end)
            if split_pos != -1 and split_pos > start:
                end = split_pos
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        start = end
    return chunks


class PDF(FPDF):
    def __init__(self):
        super().__init__()
        self.set_auto_page_break(auto=True, margin=15)
        self.has_unicode_font = False

        if FONT_REGULAR:
            try:
                self.add_font("DejaVuSans", "", FONT_REGULAR, uni=True)
                bold_to_use = FONT_BOLD if FONT_BOLD else FONT_REGULAR
                self.add_font("DejaVuSans", "B", bold_to_use, uni=True)
                self.has_unicode_font = True
            except Exception as e:
                print(f"⚠️ تحذير: تعذر تسجيل الخط العربي في FPDF: {e}")

    def body_font(self, style: str = "", size: int = 10):
        if self.has_unicode_font:
            self.set_font("DejaVuSans", style, size)
        else:
            # استخدام خط افتراضي آمن للأحرف اللاتينية فقط إذا غاب خط Unicode
            self.set_font("Helvetica", style, size)

    def header(self):
        self.body_font("B", 11)
        self.cell(0, 10, "AI Engineering & Document Report", ln=True, align="C")
        self.ln(3)

    def write_smart_block(self, text: str, font_size: int = 10, line_h: float = 6.5, force_ar: bool = False):
        if not text:
            return
        self.body_font("", font_size)
        for paragraph in text.splitlines():
            p = paragraph.strip()
            if not p:
                self.ln(line_h * 0.5)
                continue
            for sub_part in split_text_chunks(p, chunk_size=900):
                rendered = reshape_ar(sub_part) if (force_ar and self.has_unicode_font) else sub_part
                if not self.has_unicode_font:
                    rendered = rendered.encode("latin-1", errors="ignore").decode("latin-1")
                if rendered.strip():
                    self.multi_cell(0, line_h, txt=rendered)


def extract_text(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        pages_text = []
        with pdfplumber.open(file_path) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                t = page.extract_text()
                if t and t.strip():
                    pages_text.append(f"[Page {idx}]\n{t.strip()}")
        return "\n\n".join(pages_text).strip()

    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read().strip()


def compute_stats(text: str) -> dict:
    words = re.findall(r"\b\w+\b", text, flags=re.UNICODE)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    chars = len(text)
    short_words = sum(1 for w in words if len(w) <= 3)
    medium_words = sum(1 for w in words if 4 <= len(w) <= 7)
    long_words = sum(1 for w in words if len(w) >= 8)
    avg_word_len = round(sum(len(w) for w in words) / len(words), 1) if words else 0.0

    return {
        "words": len(words),
        "lines": len(lines),
        "chars": chars,
        "avg_word_len": avg_word_len,
        "short_words": short_words,
        "medium_words": medium_words,
        "long_words": long_words,
    }


def generate_chart(stats: dict, output_path: str):
    if FONT_REGULAR:
        plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    labels = [
        reshape_ar("كلمات قصيرة (1-3)"),
        reshape_ar("كلمات متوسطة (4-7)"),
        reshape_ar("كلمات طويلة (8+)"),
    ]
    values = [stats["short_words"], stats["medium_words"], stats["long_words"]]
    colors = ["#4e79a7", "#59a14f", "#e15759"]

    bars = ax.bar(labels, values, color=colors, width=0.55)
    ax.set_ylabel(reshape_ar("عدد الكلمات"))
    ax.set_title(reshape_ar("توزيع أطوال الكلمات في المستند"))

    for bar in bars:
        h = bar.get_height()
        ax.annotate(
            f"{int(h)}",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=9,
        )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150)
    plt.close(fig)


def call_gemini(prompt: str) -> str:
    if not gemini_client:
        return ""
    try:
        response = gemini_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        return (response.text or "").strip()
    except Exception:
        return ""


def analyze_with_ai(text: str) -> dict:
    if not text:
        return {
            "summary_ar": "لم يتم العثور على نص مقروء داخل الملف لتحليله.",
            "iraqi_ar": "عيني، هذا الملف ما بيه نص واضح ينقري حالياً؛ جرب ملف PDF نصي أو ملف txt.",
        }

    if not gemini_client:
        return {
            "summary_ar": "لم يتم ضبط GEMINI_API_KEY في متغيرات البيئة. تم استخراج النص وحساب الإحصائيات فقط.",
            "iraqi_ar": "عيني، حتى أترجملك وأشرحلك محتوى الملف فعلياً، ضيف GEMINI_API_KEY بمتغيرات البيئة.",
        }

    try:
        chunks = split_text_chunks(text, chunk_size=4500)[:MAX_CHUNKS_FOR_AI]

        if len(chunks) == 1:
            prompt = (
                "أنت مساعد هندسي وتعليمي خبير. حلل النص التالي بدقة وأرجع:\n"
                "1) ملخصاً عربياً منظماً يغطي الأفكار والمفاهيم الأساسية.\n"
                "2) شرحاً مبسطاً وسلساً باللهجة العراقية الودية.\n"
                "افصل بين القسمين بالعنوان الدقيق [IRAQI_EXPLANATION].\n\n"
                f"النص:\n{chunks[0]}"
            )
            out = call_gemini(prompt)
        else:
            partial_notes = []
            for idx, ch in enumerate(chunks, start=1):
                part_prompt = (
                    f"لخّص المقطع رقم {idx} من {len(chunks)} بدقة وباللغة العربية:\n\n{ch}"
                )
                note = call_gemini(part_prompt)
                if note:
                    partial_notes.append(f"--- جزء {idx} ---\n{note}")

            combined_notes = "\n\n".join(partial_notes)
            final_prompt = (
                "بناءً على الملخصات الجزئية التالية للمستند، اكتب:\n"
                "1) ملخصاً عربياً شاملاً ومنظماً للنقاط الرئيسية.\n"
                "2) شرحاً مبسطاً وواضحاً باللهجة العراقية الودية.\n"
                "افصل بين القسمين بالعنوان الدقيق [IRAQI_EXPLANATION].\n\n"
                f"{combined_notes}"
            )
            out = call_gemini(final_prompt)

        if not out:
            raise Exception("استجابة النموذج فارغة.")

        if "[IRAQI_EXPLANATION]" in out:
            summary_part, iraqi_part = out.split("[IRAQI_EXPLANATION]", 1)
        else:
            summary_part, iraqi_part = out, out

        return {
            "summary_ar": summary_part.strip() or "تعذر توليد ملخص عربي.",
            "iraqi_ar": iraqi_part.strip() or "تعذر توليد شرح باللهجة العراقية.",
        }

    except Exception as e:
        return {
            "summary_ar": f"تعذر إكمال التحليل عبر الذكاء الاصطناعي حالياً: {e}",
            "iraqi_ar": "عيني، صار خلل مؤقت بالاتصال بالذكاء الاصطناعي؛ راجع المفتاح أو الحصة وجرب مرة ثانية.",
        }


def build_pdf(raw_text: str, ai_out: dict, stats: dict, chart_path: str, output_pdf_path: str):
    pdf = PDF()
    pdf.add_page()

    # الملخص العربي
    pdf.body_font("B", 12)
    ar_heading = "--- الملخص والتحليل العربي ---"
    pdf.cell(
        0,
        10,
        txt=reshape_ar(ar_heading) if pdf.has_unicode_font else ar_heading,
        ln=True,
    )
    pdf.write_smart_block(ai_out["summary_ar"], font_size=10, line_h=6.5, force_ar=True)

    # الشرح باللهجة العراقية
    pdf.add_page()
    pdf.body_font("B", 12)
    iq_heading = "--- الشرح باللهجة العراقية ---"
    pdf.cell(
        0,
        10,
        txt=reshape_ar(iq_heading) if pdf.has_unicode_font else iq_heading,
        ln=True,
    )
    pdf.write_smart_block(ai_out["iraqi_ar"], font_size=10, line_h=6.5, force_ar=True)

    # الإحصائيات والمخطط
    pdf.add_page()
    pdf.body_font("B", 12)
    st_heading = "--- الإحصائيات والمخطط البياني ---"
    pdf.cell(
        0,
        10,
        txt=reshape_ar(st_heading) if pdf.has_unicode_font else st_heading,
        ln=True,
    )
    pdf.body_font("", 10)
    stats_summary = (
        f"Total Words: {stats['words']} | Lines: {stats['lines']} | "
        f"Characters: {stats['chars']} | Avg Word Length: {stats['avg_word_len']}"
    )
    pdf.multi_cell(0, 7, txt=stats_summary)

    if os.path.exists(chart_path):
        pdf.ln(5)
        pdf.image(chart_path, x=30, w=150)

    # مقتطف من النص الأصلي
    if raw_text:
        pdf.add_page()
        pdf.body_font("B", 11)
        pdf.cell(0, 10, txt="--- Extracted Source Excerpt ---", ln=True)
        excerpt = raw_text[:2500]
        pdf.write_smart_block(excerpt, font_size=9, line_h=6.0, force_ar=True)

    pdf.output(output_pdf_path)


def _process_document_job(message):
    job_id = uuid.uuid4().hex[:8]
    input_path = None
    chart_path = os.path.join(OUTPUT_DIR, f"chart_{message.chat.id}_{job_id}.png")
    output_pdf_path = os.path.join(OUTPUT_DIR, f"report_{message.chat.id}_{job_id}.pdf")

    try:
        file_size = message.document.file_size or 0
        if file_size > MAX_FILE_BYTES:
            bot.reply_to(
                message,
                "⚠️ حجم الملف كبير جداً. الحد الأقصى المسموح به حالياً هو 15 ميغابايت.",
            )
            return

        bot.reply_to(message, "⏳ جاري استلام الملف وتحليله وإعداد التقرير...")

        file_info = bot.get_file(message.document.file_id)
        downloaded = bot.download_file(file_info.file_path)

        safe_name = os.path.basename(message.document.file_name or "document.pdf")
        input_path = os.path.join(UPLOAD_DIR, f"{message.chat.id}_{job_id}_{safe_name}")
        with open(input_path, "wb") as f:
            f.write(downloaded)

        raw_text = extract_text(input_path)
        stats = compute_stats(raw_text)
        generate_chart(stats, chart_path)
        ai_out = analyze_with_ai(raw_text)
        build_pdf(raw_text, ai_out, stats, chart_path, output_pdf_path)

        with open(output_pdf_path, "rb") as pdf_file:
            bot.send_document(
                message.chat.id,
                pdf_file,
                caption=(
                    "✅ تم تجهيز التقرير التحليلي بنجاح!\n"
                    f"📊 الكلمات: {stats['words']} | الأسطر: {stats['lines']}"
                ),
            )

    except Exception as e:
        bot.reply_to(message, f"❌ حدث خطأ أثناء معالجة الملف: {str(e)}")

    finally:
        for path in (input_path, chart_path, output_pdf_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


@bot.message_handler(commands=["start", "help"])
def send_welcome(message):
    bot.reply_to(
        message,
        "أهلاً بك! أرسل ملف PDF أو ملفاً نصياً وسأقوم بـ:\n"
        "1. استخراج النص وحساب إحصائياته وتوزيع أطوال الكلمات.\n"
        "2. تلخيصه وشرحه باللهجة العراقية عبر الذكاء الاصطناعي.\n"
        "3. إنشاء ملف PDF متكامل متعدد الصفحات مع مخطط بياني.",
    )


@bot.message_handler(content_types=["document"])
def handle_docs(message):
    executor.submit(_process_document_job, message)


if __name__ == "__main__":
    print("🤖 البوت يعمل بأقصى جاهزية...")
    try:
        bot.remove_webhook()
    except Exception:
        pass
    
    import time
    from telebot.apihelper import ApiTelegramException

    while True:
        try:
            bot.infinity_polling(timeout=30, long_polling_timeout=25)
        except ApiTelegramException as e:
            if e.error_code == 409:
                print("⚠️ تعارض 409: نسخة أخرى تستخدم التوكن. إعادة المحاولة بعد 10 ثوانٍ...")
                time.sleep(10)
            else:
                print(f"⚠️ خطأ Telegram API ({e.error_code}): {e}. إعادة المحاولة بعد 5 ثوانٍ...")
                time.sleep(5)
        except Exception as e:
            print(f"⚠️ خطأ غير متوقع: {e}. إعادة المحاولة بعد 5 ثوانٍ...")
            time.sleep(5)
