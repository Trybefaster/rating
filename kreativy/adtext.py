"""Разбор текста объявления из библиотеки рекламы Meta.

Сборщик сохраняет текст карточки целиком: подпись, потом строка с доменом («API.WHATSAPP.COM»), заголовок, описание и надпись на кнопке;
у карусели такой хвост повторяется для каждого кадра. У части объявлений сверху и снизу попала обвязка самой страницы библиотеки.
Здесь всё это раскладывается по частям, чтобы на карточке была чистая подпись, заголовок и кнопка, как в самом объявлении.
"""
import re

CTA_RU = {
    "send whatsapp message": "Отправить сообщение в WhatsApp", "learn more": "Подробнее", "see details": "Подробнее", "book now": "Забронировать",
    "book travel": "Забронировать", "install now": "Установить", "visit instagram profile": "Открыть профиль Instagram",
    "apply now": "Подать заявку", "send message": "Отправить сообщение", "subscribe": "Подписаться", "download": "Скачать",
    "get quote": "Узнать стоимость", "contact us": "Связаться с нами", "sign up": "Регистрация", "shop now": "В магазин", "call now": "Позвонить",
    "get offer": "Получить предложение", "use app": "Открыть приложение", "watch more": "Смотреть ещё", "follow": "Подписаться",
    "get tickets": "Купить билеты", "buy tickets": "Купить билеты", "order now": "Заказать", "see menu": "Посмотреть меню",
    "request time": "Запросить время", "get directions": "Как добраться", "open link": "Открыть ссылку", "listen now": "Слушать",
    "visit facebook page": "Открыть страницу Facebook", "view instagram profile": "Открыть профиль Instagram", "chat now": "Начать чат",
}
CTA_KNOWN = {v.lower() for v in CTA_RU.values()} | {
    "узнать больше", "начать чат", "установить сейчас", "посмотреть", "купить", "в whatsapp", "написать в whatsapp", "перейти", "получить доступ",
    "оставить заявку", "заказать", "смотреть", "играть", "скачать", "узнать стоимость", "зарегистрироваться", "напишите нам в whatsapp",
}
MARKER = re.compile(r"^(?:(?:[A-Z0-9-]+\.)+[A-Z]{2,}(?:/\S*)?|WHATSAPP|MESSENGER|INSTAGRAM|FACEBOOK)$")
HEAD_CUT = re.compile(r"^.*?\nИнформация об объявлении\n[^\n]*\nРеклама\n", re.S)
FOOT_CUT = re.compile(r"\n(?:Статус системы|Ad Library API|System status)\b.*\Z", re.S)
CARD_HEAD_CUT = re.compile(r"\A\s*(?:Активно|Неактивно)\n.*?\nРеклама\n", re.S)


def cta_ru(label: str) -> str:
    label = (label or "").strip()
    return CTA_RU.get(label.lower(), label)


def _is_cta(line: str, last: bool = False) -> bool:
    low = line.strip().lower()
    if low in CTA_RU or low in CTA_KNOWN:
        return True
    return last and len(low) >= 8 and any(k.startswith(low) for k in CTA_RU)  # длинный текст сборщик обрезает на полуслове


def parse(text: str, cta: str = "", adv: str = "") -> dict:
    """Возвращает подпись, заголовок, описание, надпись на кнопке и заголовки кадров (для карусели)."""
    text = (text or "").replace("\r", "").replace("\u2800", " ")  # U+2800: невидимый знак, которым делают отступы
    if "Библиотека рекламы" in text[:400] or "Ad Library" in text[:600]:
        text = HEAD_CUT.sub("", text, count=1)
    text = CARD_HEAD_CUT.sub("", text, count=1)
    if "Ad Library API" in text[-700:]:
        text = FOOT_CUT.sub("", text)
    lines = [ln.rstrip() for ln in text.split("\n")]
    marks = [i for i, ln in enumerate(lines) if MARKER.match(ln.strip())]
    # хвост начинается с первой строки домена, после которой до следующей такой же строки или до конца не больше шести непустых строк
    start = None
    for k in range(len(marks) - 1, -1, -1):
        end = marks[k + 1] if k + 1 < len(marks) else len(lines)
        if sum(1 for ln in lines[marks[k] + 1:end] if ln.strip()) > 6:
            break
        start = k
    slides, found_cta = [], ""
    body = lines
    if start is not None:
        body = lines[:marks[start]]
        for k in range(start, len(marks)):
            end = marks[k + 1] if k + 1 < len(marks) else len(lines)
            block = []
            for i, ln in enumerate(lines[marks[k] + 1:end], marks[k] + 1):
                ln = ln.strip()
                if not ln:
                    continue
                if _is_cta(ln, last=i == len(lines) - 1):
                    found_cta = found_cta or ln
                elif ln not in block:
                    block.append(ln)
            slides.append(block)
    while body and not body[-1].strip():
        body = body[:-1]
    if len(body) > 1 and _is_cta(body[-1]) and (body[-1].strip().lower() in CTA_RU or body[-1].strip() == cta):
        found_cta = found_cta or body[-1].strip()  # кнопка без строки домена
        body = body[:-1]
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "\n".join(body))).strip()
    same = re.sub(r"[\W_]+", "", (adv or "").lower())

    def head_descr(block: list) -> dict:
        # заголовок из одного адреса сайта или из названия самого рекламодателя ничего не добавляет
        head = block[0] if block else ""
        if re.sub(r"[\W_]+", "", head.lower()) in ("", same, "instagram", "whatsapp", "telegram", "facebook") or re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}/?", head.lower()):
            head = ""
        descr = " ".join(block[1:3])
        return {"head": head[:200], "descr": descr if len(descr) <= 140 else ""}  # длинное описание повторяет саму подпись

    slides = [head_descr(b) for b in slides]
    main = next((x for x in slides if x["head"]), slides[0] if slides else {"head": "", "descr": ""})
    return {"text": text, "head": main["head"], "descr": main["descr"], "cta": cta_ru(cta or found_cta), "slides": slides if len(slides) > 1 else []}
