"""Проверки разбора текста объявления. Примеры повторяют устройство настоящих текстов из библиотеки рекламы Meta."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adtext  # noqa: E402


def test_plain_and_tail():
    p = adtext.parse("Тур в Нячанг\n\nВылет 14 января\nAPI.WHATSAPP.COM\nНячанг от 350 000 ₸\nПерелёт и отель", "Send WhatsApp Message", "Агентство")
    assert p == {"text": "Тур в Нячанг\n\nВылет 14 января", "head": "Нячанг от 350 000 ₸", "descr": "Перелёт и отель",
                 "cta": "Отправить сообщение в WhatsApp", "slides": []}
    assert adtext.parse("Просто подпись", "Подробнее")["text"] == "Просто подпись"
    assert adtext.parse("", "")["text"] == "" and adtext.parse(None)["cta"] == ""


def test_marker_without_dot_and_own_name():
    p = adtext.parse("Визы\nWHATSAPP\nSunny Travel KZ", "Отправить сообщение в WhatsApp", "Sunny Travel KZ")
    assert (p["text"], p["head"]) == ("Визы", "")  # название самого рекламодателя заголовком не показываем
    assert adtext.parse("Текст\nINSTAGRAM.COM\ninstagram.com", "Visit Instagram Profile")["head"] == ""


def test_carousel_heads_and_button():
    p = adtext.parse("Выбирай направление\nITUNES.APPLE.COM\nВьетнам от 321 000 ₸\nInstall Now\n\nITUNES.APPLE.COM\nГрузия зовёт\nInstall Now", "", "HT")
    assert p["text"] == "Выбирай направление" and p["cta"] == "Установить" and p["head"] == "Вьетнам от 321 000 ₸"
    assert [s["head"] for s in p["slides"]] == ["Вьетнам от 321 000 ₸", "Грузия зовёт"]
    cut = adtext.parse("Подпись\nINSTAGRAM.COM\nVisit Instagram Profile\nINSTAGRAM.COM\nVisit Instagram Prof", "")
    assert cut["cta"] == "Открыть профиль Instagram" and cut["head"] == ""


def test_site_name_inside_text_is_kept():
    body = "Наш сайт:\nHT.KZ\nтам туры\nотели\nперелёты\nстраховки\nтрансферы\nи ещё одна строка\nпоследняя"
    assert adtext.parse(body, "Подробнее")["text"] == body


def test_page_chrome_is_removed():
    raw = ("Информация\nФедор\nБиблиотека рекламы\nОтчет Библиотеки рекламы\nAd Library API\nФильтры (1)\nАктивно\nID Библиотеки: 17\n"
           "Информация об объявлении\nballotravel\nРеклама\nСо мной путешествовать легко\n\nПиши\nINSTAGRAM.COM\nballotravel\nОткрыть профиль Instagram\n"
           "Статус системы\nAd Library APIИнформация о рекламе\nРусский")
    p = adtext.parse(raw, "Открыть профиль Instagram", "ballotravel")
    assert p["text"] == "Со мной путешествовать легко\n\nПиши" and p["head"] == "" and p["cta"] == "Открыть профиль Instagram"
