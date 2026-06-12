import asyncio
import os
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
GIGACHAT_CREDENTIALS = os.getenv("GIGACHAT_CREDENTIALS")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
giga = GigaChat(credentials=GIGACHAT_CREDENTIALS, verify_ssl_certs=False, model="GigaChat:latest")

# База данных
DB_PATH = "heartscan.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            gdf15 REAL,
            esm1 REAL,
            crp REAL,
            tnf REAL,
            syntax_score REAL,
            interpretation TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS recommendations (
            user_id INTEGER PRIMARY KEY,
            last_recommendation TEXT NOT NULL,
            timestamp TEXT NOT NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS psycho_tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            total_score INTEGER NOT NULL,
            answers TEXT NOT NULL
        )
    ''')
    conn.commit()
    conn.close()

def save_result(user_id, data, syntax, interpretation):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO results (user_id, timestamp, gdf15, esm1, crp, tnf, syntax_score, interpretation)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        user_id, datetime.now().isoformat(),
        data['gdf15'], data['esm1'], data['crp'], data['tnf'],
        syntax, interpretation
    ))
    conn.commit()
    conn.close()

def get_user_history(user_id, limit=5):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT timestamp, syntax_score, interpretation
        FROM results
        WHERE user_id = ?
        ORDER BY timestamp DESC
        LIMIT ?
    ''', (user_id, limit))
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_all_user_results(user_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT timestamp, syntax_score
        FROM results
        WHERE user_id = ?
        ORDER BY timestamp ASC
    ''', (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def clear_user_history(user_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM results WHERE user_id = ?', (user_id,))
    cursor.execute('DELETE FROM recommendations WHERE user_id = ?', (user_id,))
    cursor.execute('DELETE FROM psycho_tests WHERE user_id = ?', (user_id,))
    conn.commit()
    conn.close()

def save_recommendation(user_id, recommendation):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR REPLACE INTO recommendations (user_id, last_recommendation, timestamp)
        VALUES (?, ?, ?)
    ''', (user_id, recommendation, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_last_recommendation(user_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT last_recommendation, timestamp
        FROM recommendations
        WHERE user_id = ?
    ''', (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

def save_psycho_result(user_id, total_score, answers_list):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    answers_str = ','.join(map(str, answers_list))
    cursor.execute('''
        INSERT INTO psycho_tests (user_id, timestamp, total_score, answers)
        VALUES (?, ?, ?, ?)
    ''', (user_id, datetime.now().isoformat(), total_score, answers_str))
    conn.commit()
    conn.close()

def get_last_psycho_result(user_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT total_score, timestamp, answers
        FROM psycho_tests
        WHERE user_id = ?
        ORDER BY timestamp DESC
        LIMIT 1
    ''', (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

def get_psycho_history(user_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT timestamp, total_score
        FROM psycho_tests
        WHERE user_id = ?
        ORDER BY timestamp ASC
    ''', (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_previous_psycho_result(user_id):
    """Возвращает предпоследний результат теста (если есть)"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT total_score, timestamp, answers
        FROM psycho_tests
        WHERE user_id = ?
        ORDER BY timestamp DESC
        LIMIT 1 OFFSET 1
    ''', (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

# Психологический тест
PSYCHO_QUESTIONS = [
    "Чувство тревоги или раздражительности",
    "Чувство страха, будто должно случиться что-то плохое",
    "Трудности с засыпанием или прерывистый сон",
    "Потеря интереса к тому, что раньше приносило удовольствие",
    "Чувство усталости или нехватки энергии",
    "Снижение аппетита или переедание",
    "Чувство вины или никчемности",
    "Трудности с концентрацией внимания",
    "Мысли о смерти или причинении себе вреда",
    "Ощущение, что вы двигаетесь или говорите слишком медленно (или наоборот, возбуждение)"
]

ANSWER_OPTIONS = ["Почти каждый день", "Несколько раз в неделю", "Несколько раз в месяц", "Почти никогда"]
ANSWER_WEIGHTS = {"Почти каждый день": 3, "Несколько раз в неделю": 2, "Несколько раз в месяц": 1, "Почти никогда": 0}

def interpret_psycho_score(score):
    if score <= 5:
        return "Нормальное психоэмоциональное состояние"
    elif score <= 10:
        return "Лёгкие психоэмоциональные нарушения"
    elif score <= 15:
        return "Умеренные психоэмоциональные нарушения"
    elif score <= 20:
        return "Выраженные психоэмоциональные нарушения"
    else:
        return "Тяжёлые психоэмоциональные нарушения (рекомендуется консультация психотерапевта)"

# ---------- НОВАЯ ФУНКЦИЯ: промпт для анализа динамики психотеста ----------
def get_psycho_dynamic_prompt(current_score, current_interpretation, previous_score, previous_interpretation):
    prompt = (
        f"Пациент прошёл психологический тест повторно.\n"
        f"Предыдущий результат: {previous_score} баллов ({previous_interpretation}).\n"
        f"Текущий результат: {current_score} баллов ({current_interpretation}).\n\n"
        f"Ты — медицинский помощник. Оцени динамику психоэмоционального состояния: улучшение, ухудшение или стабильность.\n"
        f"Дай короткие рекомендации (2-3 предложения) на русском языке. Если состояние ухудшилось, предложи обратиться к психологу или врачу, а также рассмотреть возможность сдачи биомаркеров (GDF‑15, ESM‑1, СРБ, ФНО‑α) для комплексной оценки.\n"
        f"Если улучшилось — похвали пациента и посоветуй закрепить результат.\n"
        f"Ответ должен быть дружелюбным и заботливым."
    )
    return prompt

# ---------- FSM состояния ----------
class Form(StatesGroup):
    waiting_consent_data = State()
    waiting_gdf15 = State()
    waiting_esm1 = State()
    waiting_crp = State()
    waiting_tnf = State()
    waiting_recommendations_consent = State()
    waiting_clear_confirm = State()
    waiting_psycho_start = State()
    waiting_psycho_q = State()

# ---------- Клавиатуры ----------
consent_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="✅ Даю согласие")], [KeyboardButton(text="❌ Нет, отказываюсь")]],
    resize_keyboard=True, one_time_keyboard=True
)

main_menu_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📝 Ввод новых анализов")],
        [KeyboardButton(text="🧠 Психологический тест")],
        [KeyboardButton(text="📜 История"), KeyboardButton(text="📈 Тренд")],
        [KeyboardButton(text="💾 Предыдущий ответ нейросети")],
        [KeyboardButton(text="🗑 Удалить мою историю")]
    ],
    resize_keyboard=True
)

yes_no_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Да, хочу рекомендации")], [KeyboardButton(text="Нет, спасибо")]],
    resize_keyboard=True, one_time_keyboard=True
)

confirm_clear_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="✅ Да, удалить мою историю")], [KeyboardButton(text="❌ Нет, отмена")]],
    resize_keyboard=True, one_time_keyboard=True
)

def get_psycho_answer_kb():
    buttons = [[KeyboardButton(text=opt)] for opt in ANSWER_OPTIONS]
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True, one_time_keyboard=True)

# ---------- Функции расчёта SYNTAX ----------
def calculate_syntax(gdf15, esm1, crp, tnf):
    return -6.001 + 0.026 * gdf15 + 0.151 * esm1 + 0.208 * crp + 0.238 * tnf

def interpret_syntax(syntax):
    if syntax < 23:
        return "Низкий уровень развития АКА"
    elif 23 <= syntax <= 33:
        return "Есть риск развития АКА"
    else:
        return "Высокий уровень угрозы АКА"

# ---------- Промпт с учётом психологического теста и динамики ----------
def get_personalized_prompt(data, syntax, interpretation, psycho_score=None, psycho_interpretation=None,
                            prev_psycho_score=None, previous_syntax=None, previous_interpretation=None):
    base = (
        f"Пациент: GDF-15 = {data['gdf15']} пг/мл, ESM-1 = {data['esm1']} нг/мл, "
        f"СРБ = {data['crp']} мг/мл, ФНО-α = {data['tnf']} пг/мл. "
        f"Рассчитанный SYNTAX Score = {syntax:.2f}, что соответствует уровню: {interpretation}.\n"
    )
    dynamic_part = ""
    if previous_syntax is not None:
        change = syntax - previous_syntax
        if change > 0:
            dynamic_part = f"\n⚠️ **Динамика биомаркеров**: УХУДШЕНИЕ (SYNTAX вырос на {change:.2f}).\n"
        elif change < 0:
            dynamic_part = f"\n✅ **Динамика биомаркеров**: УЛУЧШЕНИЕ (SYNTAX снизился на {abs(change):.2f}).\n"
        else:
            dynamic_part = f"\n➡️ **Динамика биомаркеров**: SYNTAX стабилен.\n"

    psycho_part = ""
    if psycho_score is not None:
        psycho_part = f"\n🧠 **Результат психологического теста**: {psycho_score} баллов ({psycho_interpretation}). "
        if prev_psycho_score is not None:
            psycho_change = psycho_score - prev_psycho_score
            if psycho_change > 0:
                psycho_part += f"По сравнению с предыдущим тестом (+{psycho_change}) состояние ухудшилось."
            elif psycho_change < 0:
                psycho_part += f"По сравнению с предыдущим тестом ({psycho_change}) состояние улучшилось."
            else:
                psycho_part += "Состояние стабильно."
        psycho_part += " Учитывайте это при рекомендациях.\n"

    risk_level = ""
    if syntax < 23:
        risk_level = "низкого риска"
    elif 23 <= syntax <= 33:
        risk_level = "умеренного риска"
    else:
        risk_level = "высокого риска"

    prompt = base + dynamic_part + psycho_part + f"""
Ты — опытный кардиолог. Пациент относится к группе {risk_level} развития АКА.
Дай персонализированные рекомендации:
1. По лечению сердечно-сосудистых рисков (статины, антиагреганты, контроль АД и т.д.) с учётом динамики.
2. По психоэмоциональной поддержке: если психологический тест показывает нарушения, предложи методы снижения тревоги (дыхательные упражнения, консультация психолога, при необходимости — медикаментозная коррекция).
3. Если есть ухудшение по SYNTAX или психоэмоциональному состоянию, посоветуй пройти дополнительные анализы (биомаркеры) или обратиться к врачу.
4. Ответ дай на русском языке, краткий, понятный пациенту.
"""
    return prompt

# ---------- Функция показа главного меню ----------
async def show_main_menu(message: Message, state: FSMContext = None):
    if state:
        await state.clear()
    await message.answer(
        "🏠 **Главное меню**\nВыберите действие:",
        reply_markup=main_menu_kb,
        parse_mode="Markdown"
    )

# ---------- Обработчики команд и кнопок ----------
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🧪 Добро пожаловать в калькулятор **HeartScan**!\n\n"
        "Я помогаю оценить риск АКА на основе биомаркеров и психоэмоционального состояния.\n\n"
        "Пожалуйста, дайте согласие на обработку ваших данных.",
        reply_markup=consent_kb,
        parse_mode="Markdown"
    )
    await state.set_state(Form.waiting_consent_data)

@dp.message(Command("history"))
async def show_history_command(message: Message):
    await show_history(message)

@dp.message(Command("trend"))
async def show_trend_command(message: Message):
    await show_trend(message)

@dp.message(Command("clear_history"))
async def clear_history_command(message: Message, state: FSMContext):
    await clear_history_request(message, state)

# --- Согласие ---
@dp.message(Form.waiting_consent_data, F.text.casefold() == "✅ даю согласие")
async def accept_data_consent(message: Message, state: FSMContext):
    await show_main_menu(message, state)

@dp.message(Form.waiting_consent_data, F.text.casefold() == "❌ нет, отказываюсь")
async def decline_data_consent(message: Message, state: FSMContext):
    await message.answer("Вы отказались. Для повторного старта введите /start.", reply_markup=ReplyKeyboardRemove())
    await state.clear()

@dp.message(Form.waiting_consent_data)
async def wrong_consent(message: Message):
    await message.answer("Пожалуйста, нажмите «✅ Даю согласие» или «❌ Нет, отказываюсь».", reply_markup=consent_kb)

# --- Главное меню ---
@dp.message(F.text == "📝 Ввод новых анализов")
async def new_analysis(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Введите **GDF-15** (фактор дифференцировки роста 15) в пг/мл:",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    await state.set_state(Form.waiting_gdf15)

@dp.message(F.text == "🧠 Психологический тест")
async def start_psycho_test(message: Message, state: FSMContext):
    await state.clear()
    await state.update_data(psycho_answers=[], psycho_q_index=0)
    await message.answer(
        "🧠 **Психологический тест** (оценка психоэмоционального состояния)\n\n"
        "Ответьте на 10 вопросов, выбрав наиболее подходящий вариант.\n"
        f"**Вопрос 1/10:** {PSYCHO_QUESTIONS[0]}",
        reply_markup=get_psycho_answer_kb(),
        parse_mode="Markdown"
    )
    await state.set_state(Form.waiting_psycho_q)

@dp.message(F.text == "📜 История")
async def menu_history(message: Message):
    await show_history(message)

@dp.message(F.text == "📈 Тренд")
async def menu_trend(message: Message):
    await show_trend(message)

@dp.message(F.text == "💾 Предыдущий ответ нейросети")
async def menu_last_recommendation(message: Message):
    user_id = message.from_user.id
    rec = get_last_recommendation(user_id)
    if rec is None:
        await message.answer("📭 У вас пока нет сохранённых рекомендаций. Пройдите оценку через «Ввод новых анализов».")
    else:
        last_rec, timestamp = rec
        dt = datetime.fromisoformat(timestamp).strftime("%d.%m.%Y %H:%M")
        await message.answer(f"💾 **Ваш последний ответ нейросети** (от {dt}):\n\n{last_rec}", parse_mode="Markdown")

@dp.message(F.text == "🗑 Удалить мою историю")
async def menu_clear_history(message: Message, state: FSMContext):
    await clear_history_request(message, state)

# --- Психологический тест: обработка ответов (ДОРАБОТАНО с вызовом GigaChat) ---
@dp.message(Form.waiting_psycho_q)
async def process_psycho_answer(message: Message, state: FSMContext):
    answer_text = message.text
    if answer_text not in ANSWER_OPTIONS:
        await message.answer("Пожалуйста, выберите вариант из кнопок.", reply_markup=get_psycho_answer_kb())
        return

    data = await state.get_data()
    answers = data.get('psycho_answers', [])
    q_index = data.get('psycho_q_index', 0)

    weight = ANSWER_WEIGHTS[answer_text]
    answers.append(weight)
    q_index += 1

    if q_index < len(PSYCHO_QUESTIONS):
        await state.update_data(psycho_answers=answers, psycho_q_index=q_index)
        await message.answer(
            f"**Вопрос {q_index + 1}/10:** {PSYCHO_QUESTIONS[q_index]}",
            reply_markup=get_psycho_answer_kb(), parse_mode="Markdown"
        )
        return

    # Тест завершён
    total_score = sum(answers)
    psycho_interpretation = interpret_psycho_score(total_score)
    user_id = message.from_user.id
    save_psycho_result(user_id, total_score, answers)

    # ---- НОВОЕ: анализ динамики через GigaChat ----
    previous = get_previous_psycho_result(user_id)  # предпоследний результат
    if previous is not None:
        prev_score, prev_timestamp, _ = previous
        prev_interpretation = interpret_psycho_score(prev_score)
        # Формируем промпт для GigaChat
        prompt = get_psycho_dynamic_prompt(total_score, psycho_interpretation, prev_score, prev_interpretation)
        await message.answer("🔄 Анализирую динамику вашего состояния с помощью ИИ... Подождите немного.")
        try:
            user_msg = Messages(role=MessagesRole.USER, content=prompt)
            chat_payload = Chat(messages=[user_msg])
            response = giga.chat(chat_payload)
            dynamic_analysis = response.choices[0].message.content
            # Сохраняем этот анализ как рекомендацию (опционально)
            save_recommendation(user_id, dynamic_analysis)
            result_text = (
                f"🧠 Ваш результат теста: {total_score} баллов ({psycho_interpretation})\n\n"
                f"📊 Сравнение с предыдущим тестом (от {datetime.fromisoformat(prev_timestamp).strftime('%d.%m.%Y %H:%M')}):\n"
                f"Предыдущий балл: {prev_score} ({prev_interpretation})\n\n"
                f"💬 Анализ и рекомендации:\n{dynamic_analysis}\n\n"
                "Вы можете также ввести биомаркеры через главное меню для комплексной оценки."
            )
            await message.answer(result_text, reply_markup=main_menu_kb)
        except Exception as e:
            await message.answer(
                f"❌ Не удалось получить анализ динамики: {str(e)}\n\n"
                f"Ваш результат: {total_score} баллов ({psycho_interpretation}).\n"
                "Вы можете повторить попытку позже или ввести биомаркеры.",
                reply_markup=main_menu_kb
            )
    else:
        # Первое прохождение теста
        await message.answer(
            f"🧠 **Результат психологического теста:**\n"
            f"Суммарный балл: {total_score} из 30\n"
            f"Интерпретация: {psycho_interpretation}\n\n"
            "Это ваш первый тест. В следующий раз я смогу сравнить динамику и дать более точные рекомендации.\n"
            "Вы можете ввести биомаркеры через главное меню для построения полного прогноза.",
            reply_markup=main_menu_kb
        )
    await state.clear()

# --- Вспомогательные функции для истории и тренда ---
async def show_history(message: Message):
    user_id = message.from_user.id
    rows = get_user_history(user_id, limit=5)
    if not rows:
        await message.answer("📭 У вас пока нет сохранённых результатов SYNTAX. Начните с «Ввод новых анализов».")
    else:
        text = "📜 **Ваши последние 5 результатов SYNTAX:**\n\n"
        for ts, syntax, interp in rows:
            dt = datetime.fromisoformat(ts).strftime("%d.%m.%Y %H:%M")
            text += f"• {dt} — SYNTAX: **{syntax:.2f}** ({interp})\n"
        await message.answer(text, parse_mode="Markdown")

    psycho_rows = get_psycho_history(user_id)
    if psycho_rows:
        text_psycho = "🧠 История психологических тестов:\n"
        for ts, score in psycho_rows[-5:]:
            dt = datetime.fromisoformat(ts).strftime("%d.%m.%Y %H:%M")
            text_psycho += f"• {dt} — балл: {score} ({interpret_psycho_score(score)})\n"
        await message.answer(text_psycho)

async def show_trend(message: Message):
    user_id = message.from_user.id
    rows = get_all_user_results(user_id)
    if len(rows) < 2:
        await message.answer("📈 Недостаточно данных для анализа тренда SYNTAX (нужно минимум 2 замера).")
    else:
        text = "📊 Динамика SYNTAX Score:\n\n"
        for ts, syntax in rows:
            dt = datetime.fromisoformat(ts).strftime("%d.%m.%Y")
            text += f"{dt}: {syntax:.2f}\n"
        first = rows[0][1]
        last = rows[-1][1]
        change = last - first
        trend_icon = "📈 растёт" if change > 0 else "📉 снижается" if change < 0 else "➡️ стабилен"
        text += f"\nИзменение: {change:+.2f} ({trend_icon})"
        await message.answer(text)

    psycho_rows = get_psycho_history(user_id)
    if len(psycho_rows) >= 2:
        text_psycho = "🧠 Динамика психологического состояния:\n\n"
        for ts, score in psycho_rows:
            dt = datetime.fromisoformat(ts).strftime("%d.%m.%Y")
            text_psycho += f"{dt}: {score} баллов ({interpret_psycho_score(score)})\n"
        first_score = psycho_rows[0][1]
        last_score = psycho_rows[-1][1]
        change_psycho = last_score - first_score
        trend_icon_psycho = "📈 ухудшение" if change_psycho > 0 else "📉 улучшение" if change_psycho < 0 else "➡️ стабильно"
        text_psycho += f"\nИзменение: {change_psycho:+.0f} баллов ({trend_icon_psycho})"
        await message.answer(text_psycho)

# --- Подтверждение удаления ---
async def clear_history_request(message: Message, state: FSMContext):
    await message.answer(
        "⚠️ **Вы уверены, что хотите удалить всю свою историю измерений, психологические тесты и сохранённые рекомендации?** Это действие необратимо.",
        reply_markup=confirm_clear_kb,
        parse_mode="Markdown"
    )
    await state.set_state(Form.waiting_clear_confirm)

@dp.message(Form.waiting_clear_confirm, F.text.casefold() == "✅ да, удалить мою историю")
async def confirm_clear(message: Message, state: FSMContext):
    user_id = message.from_user.id
    clear_user_history(user_id)
    await message.answer("✅ Ваша история удалена.", reply_markup=main_menu_kb)
    await state.clear()

@dp.message(Form.waiting_clear_confirm, F.text.casefold() == "❌ нет, отмена")
async def cancel_clear(message: Message, state: FSMContext):
    await message.answer("Операция отменена.", reply_markup=main_menu_kb)
    await state.clear()

@dp.message(Form.waiting_clear_confirm)
async def wrong_clear(message: Message):
    await message.answer("Пожалуйста, выберите вариант из кнопок.", reply_markup=confirm_clear_kb)

# ---------- Ввод биомаркеров (без изменений) ----------
@dp.message(Form.waiting_gdf15)
async def process_gdf15(message: Message, state: FSMContext):
    try:
        value = float(message.text.replace(',', '.'))
        await state.update_data(gdf15=value)
        await message.answer("Введите **ESM-1** (специфическая молекула эндотелиальных клеток-1) в нг/мл:", parse_mode="Markdown")
        await state.set_state(Form.waiting_esm1)
    except ValueError:
        await message.answer("❌ Ошибка: введите число (например, 12.5). Попробуйте ещё раз для GDF-15:")

@dp.message(Form.waiting_esm1)
async def process_esm1(message: Message, state: FSMContext):
    try:
        value = float(message.text.replace(',', '.'))
        await state.update_data(esm1=value)
        await message.answer("Введите **СРБ** (С-реактивный белок) в мг/мл:", parse_mode="Markdown")
        await state.set_state(Form.waiting_crp)
    except ValueError:
        await message.answer("❌ Ошибка: введите число. Попробуйте ещё раз для ESM-1:")

@dp.message(Form.waiting_crp)
async def process_crp(message: Message, state: FSMContext):
    try:
        value = float(message.text.replace(',', '.'))
        await state.update_data(crp=value)
        await message.answer("Введите **ФНО-α** (фактор некроза опухоли альфа) в пг/мл:", parse_mode="Markdown")
        await state.set_state(Form.waiting_tnf)
    except ValueError:
        await message.answer("❌ Ошибка: введите число. Попробуйте ещё раз для СРБ:")

@dp.message(Form.waiting_tnf)
async def process_tnf(message: Message, state: FSMContext):
    try:
        value = float(message.text.replace(',', '.'))
        await state.update_data(tnf=value)
        data = await state.get_data()
        syntax = calculate_syntax(data['gdf15'], data['esm1'], data['crp'], data['tnf'])
        interpretation = interpret_syntax(syntax)

        user_id = message.from_user.id

        prev_results = get_all_user_results(user_id)
        previous_syntax = prev_results[-1][1] if prev_results else None
        previous_interpretation = interpret_syntax(previous_syntax) if previous_syntax else None

        psycho_last = get_last_psycho_result(user_id)
        psycho_score = psycho_last[0] if psycho_last else None
        psycho_interpretation = interpret_psycho_score(psycho_score) if psycho_score is not None else None
        # Для динамики психо нужен предпоследний результат
        prev_psycho = get_previous_psycho_result(user_id)
        prev_psycho_score = prev_psycho[0] if prev_psycho else None

        save_result(user_id, data, syntax, interpretation)
        await state.update_data(syntax=syntax, interpretation=interpretation,
                                previous_syntax=previous_syntax, previous_interpretation=previous_interpretation,
                                psycho_score=psycho_score, psycho_interpretation=psycho_interpretation,
                                prev_psycho_score=prev_psycho_score)

        result_text = (
            f"📊 Результат расчёта SYNTAX Score: {syntax:.2f}\n\n"
            f"🧬 Заключение: {interpretation}\n"
        )
        if psycho_score is not None:
            result_text += f"\n🧠 Психологический статус: {psycho_score} баллов ({psycho_interpretation})\n"
        result_text += "\nХотите получить персонализированные рекомендации с учётом всех данных (включая психологическое состояние)?"

        await message.answer(result_text, reply_markup=yes_no_kb)
        await state.set_state(Form.waiting_recommendations_consent)

    except ValueError:
        await message.answer("❌ Ошибка: введите число. Попробуйте ещё раз для ФНО-α:")

# ---------- Рекомендации с учётом психологического теста ----------
@dp.message(Form.waiting_recommendations_consent, F.text.casefold().in_(["да, хочу рекомендации", "да"]))
async def accept_recommendations(message: Message, state: FSMContext):
    data = await state.get_data()
    syntax = data['syntax']
    interpretation = data['interpretation']
    previous_syntax = data.get('previous_syntax')
    previous_interpretation = data.get('previous_interpretation')
    psycho_score = data.get('psycho_score')
    psycho_interpretation = data.get('psycho_interpretation')
    prev_psycho_score = data.get('prev_psycho_score')

    prompt = get_personalized_prompt(
        data, syntax, interpretation,
        psycho_score=psycho_score, psycho_interpretation=psycho_interpretation,
        prev_psycho_score=prev_psycho_score,
        previous_syntax=previous_syntax, previous_interpretation=previous_interpretation
    )

    await message.answer(
        "🩺 Формирую персональные рекомендации с учётом биомаркеров, динамики и психоэмоционального состояния... Подождите немного.")

    try:
        user_message = Messages(role=MessagesRole.USER, content=prompt)
        chat_payload = Chat(messages=[user_message])
        response = giga.chat(chat_payload)
        recommendations = response.choices[0].message.content

        user_id = message.from_user.id
        save_recommendation(user_id, recommendations)

        await message.answer(
            f"💊 **Персонализированные рекомендации (SYNTAX = {syntax:.2f}, {interpretation}):**\n\n{recommendations}",
            reply_markup=main_menu_kb,
            parse_mode="Markdown"
        )
    except Exception as e:
        await message.answer(f"❌ Не удалось получить рекомендации: {str(e)}. Попробуйте позже.",
                             reply_markup=main_menu_kb)
    await state.clear()

@dp.message(Form.waiting_recommendations_consent, F.text.casefold().in_(["нет, спасибо", "нет"]))
async def decline_recommendations(message: Message, state: FSMContext):
    await message.answer("Хорошо! Возвращаюсь в главное меню.", reply_markup=main_menu_kb)
    await state.clear()

@dp.message(Form.waiting_recommendations_consent)
async def wrong_recommendation_consent(message: Message):
    await message.answer("Пожалуйста, ответьте «Да, хочу рекомендации» или «Нет, спасибо».", reply_markup=yes_no_kb)

# ---------- Обработка неизвестных сообщений ----------
@dp.message(StateFilter(None))
async def unknown_message(message: Message):
    if message.text and message.text.startswith('/'):
        await message.answer("Неизвестная команда. Используйте /start или кнопки меню.")
    else:
        await message.answer("Пожалуйста, используйте кнопки меню или введите /start.", reply_markup=main_menu_kb)

async def main():
    init_db()
    print("HeartScan бот запущен. Психологический тест теперь анализирует динамику через GigaChat.")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())