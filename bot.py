"""Школьный проект «Репетитор по физике». Python 3.11+, aiogram 3.x."""

import asyncio
import json
import os
import random
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup
from openai import APIError, AsyncOpenAI


# ── 1. Настройки проекта ────────────────────────────────────────────
# Значения читаются из переменных окружения консоли PythonAnywhere.
# Так исходный код можно показать на защите, не показывая ключи.
BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_URL = "https://api.groq.com/openai/v1"
MODEL = "openai/gpt-oss-120b"
# Файл будет лежать рядом с bot.py независимо от папки запуска.
STATS_FILE = Path(__file__).resolve().with_name("stats.json")

KIN = "Кинематика"
DYN = "Динамика"
THERM = "Термодинамика"
FREE = "Свободный вопрос"
BASIC = "Базовый (ОГЭ)"
ADV = "Профильный (ЕГЭ)"

HOME = "🏠 Главное меню"
PROGRESS = "📊 Мой прогресс"
THEORY = "📖 Теория"
FORMULAS = "📐 Формулы"
TASK = "✏️ Задача"
QUIZ = "📝 Тест"
HINT = "💡 Дай подсказку"
NEXT = "Дальше →"
BACK = "↩️ В меню темы"
MORE_TASK = "Ещё задачу"
MORE_QUIZ = "Ещё вопрос теста"

router = Router()
# Проект рассчитан на личный диалог ученика с ботом.
router.message.filter(F.chat.type == "private")


# ── 2. Конечный автомат и клавиатуры ───────────────────────────────
# Состояние определяет смысл следующего сообщения. Например, «2»
# в тесте означает номер варианта, а в задаче — числовой ответ.
class Lesson(StatesGroup):
    topic = State()
    level = State()
    menu = State()
    theory = State()
    answer = State()
    free = State()


def keyboard(*rows):
    """Каждый переданный ряд превращается в ряд кнопок Telegram."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=label) for label in row]
            for row in rows
        ],
        resize_keyboard=True,
    )


MAIN_KB = keyboard((KIN, DYN), (THERM, FREE), (PROGRESS,))
LEVEL_KB = keyboard((BASIC,), (ADV,), (HOME,))
TOPIC_KB = keyboard((THEORY, FORMULAS), (TASK, QUIZ), (HOME,))


# ── 3. Учебные материалы ───────────────────────────────────────────
# Каждый элемент последовательности — одно отдельное сообщение.
# Третий блок зависит от уровня. Ученик сам управляет темпом.
BLOCKS = {
    KIN: (
        "Скорость показывает, как быстро меняется положение тела. "
        "Например, при равномерном движении со скоростью 4 м/с "
        "тело за каждую секунду проходит 4 метра.",
        "Ускорение показывает, на сколько меняется скорость за секунду. "
        "Для движения вдоль оси: aₓ = (vₓ − v₀ₓ) / t.",
        {
            BASIC: "Пример: скорость выросла с 3 до 9 м/с за 2 с. "
                   "Изменение скорости равно 6 м/с, ускорение — 3 м/с².",
            ADV: "При постоянном ускорении график vₓ(t) — прямая. "
                 "Перемещение равно площади под графиком с учётом знака: "
                 "Δx = (v₀ₓ + vₓ)t / 2. При смене направления "
                 "для вычисления пути сложи модули площадей отдельных участков.",
        },
    ),
    DYN: (
        "Сила описывает взаимодействие тел. Чтобы узнать, как изменится "
        "скорость, сначала выясни, какие силы действуют на выбранное тело.",
        "Второй закон Ньютона: сумма сил равна произведению массы на "
        "ускорение. Вдоль одной оси силы складывают с учётом направления.",
        {
            BASIC: "Пример: тело массой 3 кг тянут вправо с силой 12 Н. "
                   "Если остальные силы уравновешены, ускорение равно "
                   "12 / 3 = 4 м/с² вправо.",
            ADV: "Если брусок скользит по горизонтали, а тяга направлена "
                 "горизонтально, N = mg. Сила трения скольжения равна μmg. "
                 "При движении в сторону тяги: maₓ = Fтяги − μmg.",
        },
    ),
    THERM: (
        "Внутренняя энергия связана с движением и взаимодействием частиц. "
        "Её можно изменить теплопередачей или совершением работы.",
        "Для нагревания вещества без фазового перехода нужно количество "
        "теплоты Q = cmΔT. Здесь c — удельная теплоёмкость, m — масса, "
        "ΔT — изменение температуры.",
        {
            BASIC: "Пример: для нагревания 2 кг воды на 1 °C нужно "
                   "4200 × 2 × 1 = 8400 Дж. При вдвое большем изменении "
                   "температуры понадобится вдвое больше теплоты.",
            ADV: "Первый закон термодинамики: ΔU = Q − A, где A — работа "
                 "самого газа. При изобарном расширении A = pΔV. "
                 "Удобное сочетание единиц: 1 кПа × 1 л = 1 Дж.",
        },
    ),
}

SHEETS = {
    KIN: (
        "📐 Кинематика\n"
        "• vср = s / t — средняя путевая скорость.\n"
        "• aₓ = (vₓ − v₀ₓ) / t — ускорение, если оно постоянно.\n"
        "• vₓ = v₀ₓ + aₓt.\n"
        "• Δx = v₀ₓt + aₓt² / 2.\n"
        "Последние две формулы — для постоянного ускорения.\n"
        "Единицы СИ: путь — м, время — с, скорость — м/с."
    ),
    DYN: (
        "📐 Динамика\n"
        "• ΣFₓ = maₓ — второй закон Ньютона в проекции на ось.\n"
        "• Fтяж = mg — модуль силы тяжести вблизи поверхности Земли.\n"
        "• Fтр = μN — модуль силы трения скольжения.\n"
        "• Fупр = k|Δl| — модуль силы упругости по закону Гука.\n"
        "Массу подставляй в кг, силу — в Н. 1 Н = 1 кг·м/с²."
    ),
    THERM: (
        "📐 Термодинамика\n"
        "• Q = cmΔT — нагревание без фазового перехода.\n"
        "• Q = λm — теплота плавления при температуре плавления.\n"
        "• ΔU = Q − A — первый закон; A — работа газа.\n"
        "• A = p(V₂ − V₁) — работа газа при постоянном давлении.\n"
        "В СИ: p — Па, V — м³, энергия и работа — Дж."
    ),
}


# ── 4. Генератор учебных заданий ──────────────────────────────────
# Это авторские тренировочные задания в стиле экзаменов.
# Краткий числовой ответ — экзаменационная тренировка, а тест с
# вариантами — отдельный учебный режим для отработки той же темы.
@dataclass
class Exercise:
    question: str
    value: int
    unit: str
    hint: str
    solution: str
    # Ключ — характерное ошибочное число, значение — его разбор.
    mistakes: dict


def generate(topic, level):
    """Создаёт условие, точный ответ, подсказку и разбор из одних данных."""
    t = random.randint(3, 8)
    m = random.randint(2, 7)
    a = random.randint(2, 5)

    if topic == KIN:
        v0 = random.randint(2, 7)
        v = v0 + a * t
        if level == BASIC:
            return Exercise(
                f"Велосипедист равноускоренно разогнался с {v0} до "
                f"{v} м/с за {t} с. Найди ускорение.",
                a, "м/с²",
                "На сколько изменилась скорость? За сколько секунд?",
                f"a = (v − v₀) / t = ({v} − {v0}) / {t} = {a} м/с².",
                {v - v0: "Получилось изменение скорости за всё время. "
                          "Чтобы найти ускорение, раздели его на время."},
            )
        # Чётное время даёт целый ответ без округления.
        t = 2 * t
        v = v0 + a * t
        s = (v0 + v) * t // 2
        return Exercise(
            f"Тело движется прямолинейно без смены направления. "
            f"За {t} с скорость равномерно выросла с {v0} до {v} м/с. "
            "Найди пройденный путь.",
            s, "м",
            "Представь график скорости. Как найти площадь трапеции под ним?",
            f"s = (v₀ + v)t / 2 = ({v0} + {v}) × {t} / 2 = {s} м.",
            {v * t: "Такой путь получился бы, если бы тело всё время "
                    "двигалось с конечной скоростью."},
        )

    if topic == DYN:
        if level == BASIC:
            force = m * a
            return Exercise(
                f"Равнодействующая сил, приложенных к тележке массой "
                f"{m} кг, равна {force} Н. Найди модуль ускорения.",
                a, "м/с²",
                "Запиши второй закон Ньютона и вырази из него ускорение.",
                f"a = F / m = {force} / {m} = {a} м/с².",
                {force * m: "Проверь, как выразить a из F = ma: "
                            "при той же силе более тяжёлое тело разгоняется медленнее."},
            )
        # При g = 10 и μ = 0,2 сила трения равна 2m ньютонов.
        friction = 2 * m
        pull = m * a + friction
        return Exercise(
            f"Брусок массой {m} кг скользит по горизонтальному столу. "
            f"Горизонтальная тяга {pull} Н направлена по движению. "
            "Коэффициент трения скольжения 0,2. Прими g = 10 м/с². "
            "Найди модуль ускорения.",
            a, "м/с²",
            "Нарисуй силы. Какая горизонтальная сила направлена против тяги?",
            f"N = mg. Fтр = 0,2 × {m} × 10 = {friction} Н. "
            f"a = ({pull} − {friction}) / {m} = {a} м/с².",
            {pull // m: "Такое ускорение получилось бы без трения. "
                        "Вычти силу трения из силы тяги."},
        )

    if level == BASIC:
        delta = random.randint(3, 12)
        q = 4200 * m * delta
        return Exercise(
            f"Воду массой {m} кг нагрели на {delta} °C. Удельная "
            "теплоёмкость воды 4200 Дж/(кг·°C). Потерь энергии нет. "
            "Сколько теплоты получила вода?",
            q, "Дж",
            "Сколько энергии нужно для нагревания одного килограмма "
            "на один градус? Что изменится для массы из условия?",
            f"Q = cmΔT = 4200 × {m} × {delta} = {q} Дж.",
            {4200 * delta: "Это количество теплоты для одного килограмма. "
                           "Учти всю массу воды."},
        )

    p = random.choice((80, 100, 120, 150))
    volume = random.randint(2, 6)
    work = p * volume
    heat = work + 100 * m
    return Exercise(
        f"При постоянном давлении {p} кПа газ расширился на {volume} л "
        f"и получил {heat} Дж теплоты. На сколько увеличилась "
        "внутренняя энергия газа?",
        heat - work, "Дж",
        "Сначала найди работу расширения. Какая часть полученной "
        "теплоты остаётся на увеличение внутренней энергии?",
        f"A = pΔV = {p} × {volume} = {work} Дж. "
        f"ΔU = Q − A = {heat} − {work} = {heat - work} Дж.",
        {heat + work: "При расширении газ сам совершает работу. "
                      "Проверь знак работы в первом законе термодинамики."},
    )


# ── 5. Статистика ─────────────────────────────────────────────────
# У каждого Telegram ID три числа. attempts — все проверенные ответы,
# tasks и quizzes — успешно завершённые задания двух типов.
# Код работает в одном процессе. Между чтением и записью нет await:
# обработчик другого ученика не вклинится в обновление файла.
def read_stats():
    try:
        return json.loads(STATS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def empty_record():
    return {"tasks": 0, "quizzes": 0, "attempts": 0}


def record_answer(user_id, mode, correct):
    stats = read_stats()
    row = stats.setdefault(str(user_id), empty_record())
    row["attempts"] += 1
    if correct:
        row["tasks" if mode == TASK else "quizzes"] += 1

    # Сначала полностью записываем новый JSON во временный файл.
    # Затем одной операцией заменяем прежнюю версию.
    temporary = STATS_FILE.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(STATS_FILE)


# ── 6. Навигация ──────────────────────────────────────────────────
# Глобальные команды зарегистрированы первыми и работают в том числе
# в момент, когда ученик решает задачу или читает теорию.
@router.message(CommandStart())
@router.message(F.text == HOME)
async def start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Lesson.topic)
    await message.answer(
        "Привет! Я репетитор по физике. Какую тему разберём?",
        reply_markup=MAIN_KB,
    )


@router.message(Lesson.topic, F.text == PROGRESS)
async def progress(message: Message):
    try:
        row = read_stats().get(str(message.from_user.id), empty_record())
    except (OSError, ValueError):
        await message.answer("Не удалось прочитать stats.json. Сообщи автору бота.")
        return

    solved = row["tasks"] + row["quizzes"]
    attempts = row["attempts"]
    accuracy = f"{100 * solved / attempts:.0f}%" if attempts else "пока нет ответов"
    await message.answer(
        f"📊 Мой прогресс\n\n"
        f"Решено задач: {row['tasks']}\n"
        f"Пройдено вопросов теста: {row['quizzes']}\n"
        f"Правильных ответов: {solved} из {attempts}\n"
        f"Точность: {accuracy}\n\n"
        "Каждая проверенная попытка учитывается. Подсказки бесплатны "
        "и на процент не влияют.",
        reply_markup=MAIN_KB,
    )


@router.message(Lesson.topic, F.text.in_({KIN, DYN, THERM, FREE}))
async def choose_topic(message: Message, state: FSMContext):
    await state.update_data(topic=message.text)
    await state.set_state(Lesson.level)
    await message.answer("Выбери уровень подготовки.", reply_markup=LEVEL_KB)


async def show_menu(message, state):
    data = await state.get_data()
    await state.set_state(Lesson.menu)
    await message.answer(
        f"{data['topic']} · {data['level']}\nЧем займёмся?",
        reply_markup=TOPIC_KB,
    )


@router.message(Lesson.level, F.text.in_({BASIC, ADV}))
async def choose_level(message: Message, state: FSMContext):
    data = await state.update_data(level=message.text)
    if data["topic"] == FREE:
        await state.set_state(Lesson.free)
        await message.answer(
            "Задай вопрос по физике. После ответа можно написать уточнение.",
            reply_markup=keyboard((HOME,)),
        )
    else:
        await show_menu(message, state)


@router.message(Lesson.theory, F.text == BACK)
@router.message(Lesson.answer, F.text == BACK)
async def back_to_topic(message: Message, state: FSMContext):
    await show_menu(message, state)


@router.message(Lesson.menu, F.text == FORMULAS)
async def formulas(message: Message, state: FSMContext):
    data = await state.get_data()
    await message.answer(SHEETS[data["topic"]], reply_markup=TOPIC_KB)


@router.message(Lesson.menu, F.text == THEORY)
@router.message(Lesson.theory, F.text == NEXT)
async def theory(message: Message, state: FSMContext):
    data = await state.get_data()
    index = 0 if message.text == THEORY else data["block"] + 1
    first, second, advanced = BLOCKS[data["topic"]]
    blocks = (first, second, advanced[data["level"]])
    if index >= len(blocks):
        await show_menu(message, state)
        return
    await state.update_data(block=index)
    await state.set_state(Lesson.theory)
    rows = [(TASK,), (BACK, HOME)]
    if index < len(blocks) - 1:
        rows.insert(0, (NEXT,))
    await message.answer(
        f"Блок {index + 1} из {len(blocks)}\n\n{blocks[index]}",
        reply_markup=keyboard(*rows),
    )


# ── 7. Выдача задания, подсказка и проверка ────────────────────────
@router.message(Lesson.menu, F.text.in_({TASK, QUIZ, MORE_TASK, MORE_QUIZ}))
@router.message(Lesson.theory, F.text == TASK)
async def new_exercise(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = generate(data["topic"], data["level"])
    mode = QUIZ if message.text in (QUIZ, MORE_QUIZ) else TASK
    text = f"{data['level']} · {data['topic']}\n\n{ex.question}"
    options = []
    rows = []

    if mode == QUIZ:
        # Один верный вариант, одна типичная ошибка и ещё одно число.
        # Дубликаты исключены. Верная кнопка меняет своё положение.
        wrong = next(iter(ex.mistakes))
        extra = ex.value + 1
        while extra in (ex.value, wrong):
            extra += 1
        options = [ex.value, wrong, extra]
        random.shuffle(options)
        text += "\n\nВыбери номер ответа:"
        for index, value in enumerate(options, 1):
            text += f"\n{index}) {value} {ex.unit}"
        rows.append(("1", "2", "3"))
    else:
        text += f"\n\nВведи число в единицах «{ex.unit}». Можно указать единицу."

    rows.extend([(HINT,), (BACK, HOME)])
    # MemoryStorage хранит объект задания до завершения диалога.
    await state.update_data(exercise=ex, mode=mode, options=options)
    await state.set_state(Lesson.answer)
    await message.answer(text, reply_markup=keyboard(*rows))


@router.message(Lesson.answer, F.text == HINT)
async def give_hint(message: Message, state: FSMContext):
    data = await state.get_data()
    await message.answer("💡 " + data["exercise"].hint)
    # Состояние остаётся Lesson.answer: следующее число относится
    # к прежнему заданию. Счётчик попыток здесь не меняется.


def parse_number(text, unit):
    """Принимает 2, 2.0, 2,0 и 2 м/с². Другие единицы просит пересчитать."""
    text = text.strip().lower().replace(",", ".").replace("−", "-")
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(.*)", text)
    if not match:
        return None
    suffix = match[2].replace(" ", "").replace("^2", "²").replace("с2", "с²")
    if suffix and suffix != unit.lower():
        return None
    return Decimal(match[1])


@router.message(Lesson.answer, F.text)
async def check_answer(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data["exercise"]
    mode = data["mode"]
    if mode == QUIZ:
        number = message.text.strip()
        if number not in ("1", "2", "3"):
            await message.answer("Выбери кнопку 1, 2 или 3.")
            return
        value = data["options"][int(number) - 1]
    else:
        value = parse_number(message.text, ex.unit)
        if value is None:
            await message.answer(
                f"Введи одно число в единицах «{ex.unit}». "
                "Эту запись я не засчитал как попытку."
            )
            return

    correct = value == ex.value
    try:
        record_answer(message.from_user.id, mode, correct)
    except (OSError, ValueError):
        await message.answer(
            "Не удалось сохранить статистику. Сообщи автору бота. "
            "Задание открыто, ответ можно отправить ещё раз."
        )
        return

    if not correct:
        # Если число соответствует знакомой ошибке — разбираем её.
        # По произвольному числу ход мысли определить невозможно,
        # поэтому даём ориентир, не приписывая ученику чужую ошибку.
        feedback = ex.mistakes.get(value, "Проверь ход решения. " + ex.hint)
        await message.answer(f"Пока неверно. {feedback}\nПопробуй ещё раз.")
        return

    # После верного ответа выходим из режима проверки. Повторная
    # отправка того же числа уже не принесёт второй зачёт.
    await state.set_state(Lesson.menu)
    again = MORE_TASK if mode == TASK else MORE_QUIZ
    await message.answer(
        "Верно! Отличная работа.\n\nРазбор: " + ex.solution,
        reply_markup=keyboard((again,), (THEORY, FORMULAS), (TASK, QUIZ), (HOME,)),
    )


# ── 8. Свободный диалог с Groq ────────────────────────────────────
@router.message(Lesson.free, F.text)
async def free_question(message: Message, state: FSMContext, tutor: AsyncOpenAI):
    data = await state.get_data()
    question = message.text.strip()
    if not question or len(question) > 2000:
        await message.answer("Пришли вопрос длиной от 1 до 2000 символов.")
        return

    # Храним три последние пары «вопрос — ответ», чтобы фразы вроде
    # «А почему?» относились к предыдущему объяснению.
    history = data.get("history", [])
    user_turn = {"role": "user", "content": question}
    instruction = (
        "Ты школьный репетитор по физике. Отвечай по-русски. "
        f"Уровень ученика: {data['level']}. "
        "Дай короткое объяснение, один пример и при необходимости формулу. "
        "Поясняй обозначения и единицы. Если для расчёта мало данных, "
        "задай уточняющий вопрос. Для тем вне физики предложи вопрос по физике."
        "Не используй LaTeX (никаких \\frac, \\(, \\[, $$) и markdown-решётки ###. Пиши формулы обычными символами, например: P = F / S, м², ×, ≈."
        "Не используй звёздочки **, решётки ### и таблицы с символом |. Оформляй всё обычным текстом и маркированными списками."
    )
    try:
        result = await tutor.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": instruction},
                *history, user_turn,
            ],
            temperature=0.4,
            max_tokens=600,
        )
        reply = (result.choices[0].message.content or "").strip()
    except APIError as error:
        print("GROQ_DEBUG:", repr(error), flush=True)
        status = getattr(error, "status_code", None)
        if status == 429:
            explanation = "Groq сообщил о лимите запросов. Попробуй позже."
        elif status in (401, 403):
            explanation = "Groq отклонил доступ. Автору бота нужно проверить ключ и доступ к API."
        else:
            explanation = "Сейчас не удаётся получить ответ от Groq. Попробуй ещё раз."
        await message.answer(f"Ошибка Groq: {error}")
        return

    if not reply:
        await message.answer("Пришёл пустой ответ. Попробуй уточнить вопрос.")
        return

    reply = reply[:3900]  # Оставляем запас до лимита сообщения Telegram.
    await message.answer(reply)
    await state.update_data(
        history=(history + [user_turn, {"role": "assistant", "content": reply}])[-6:]
    )


@router.message()
async def unexpected(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await start(message, state)
    else:
        await message.answer("Используй кнопки текущего меню или отправь /start.")


# ── 9. Точка входа: один асинхронный процесс и Long Polling ───────
async def main():
    if not BOT_TOKEN or not GROQ_API_KEY:
        raise SystemExit("Перед запуском задай BOT_TOKEN и GROQ_API_KEY в консоли.")

    # На бесплатном PythonAnywhere исходящие соединения идут через прокси.
    # Aiogram получает его явно. HTTP-клиент OpenAI читает переменные
    # окружения прокси автоматически.
    proxy = (
        os.getenv("https_proxy") or os.getenv("HTTPS_PROXY")
        or os.getenv("http_proxy") or os.getenv("HTTP_PROXY")
    )
    session = AiohttpSession(proxy=proxy)
    bot = Bot(token=BOT_TOKEN, session=session)
    dp = Dispatcher(
        storage=MemoryStorage(),
        # Два быстрых сообщения одного ученика обрабатываются по очереди.
        events_isolation=SimpleEventIsolation(),
    )
    dp.include_router(router)

    async with bot, AsyncOpenAI(
        api_key=GROQ_API_KEY, base_url=GROQ_URL, timeout=30.0, max_retries=1
    ) as tutor:
        # Telegram допускает получение обновлений через polling,
        # когда у бота отключён webhook.
        await bot.delete_webhook(drop_pending_updates=False)
        print("Бот запущен. Открой его в Telegram и отправь /start.", flush=True)
        await dp.start_polling(bot, tutor=tutor, close_bot_session=False)


if __name__ == "__main__":
    asyncio.run(main())
