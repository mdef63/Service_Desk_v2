"""Подбор статей базы знаний по тексту заявки.

Простое ранжирование: токенизируем текст заявки и сравниваем слова
с ключевыми словами и заголовками статей. Для helpdesk этого достаточно;
полноценный поиск (PostgreSQL full-text search) — возможное развитие.
"""

import re

from .models import KnowledgeArticle

# Стоп-слова, которые не должны влиять на подбор.
STOP_WORDS = frozenset({
    'и', 'в', 'не', 'что', 'он', 'на', 'я', 'с', 'со', 'как', 'а', 'то',
    'все', 'она', 'так', 'его', 'но', 'да', 'ты', 'к', 'у', 'же', 'вы',
    'за', 'бы', 'по', 'только', 'ее', 'мне', 'было', 'вот', 'от', 'меня',
    'еще', 'нет', 'о', 'из', 'ему', 'теперь', 'когда', 'даже', 'ну',
    'вдруг', 'ли', 'если', 'уже', 'или', 'ни', 'быть', 'был', 'него',
    'до', 'вас', 'нибудь', 'опять', 'уж', 'вам', 'ведь', 'там', 'потом',
    'себя', 'ничего', 'ей', 'может', 'они', 'тут', 'где', 'есть', 'надо',
    'ней', 'для', 'мы', 'тебя', 'их', 'чем', 'была', 'сам', 'чтоб', 'без',
    'будто', 'чего', 'раз', 'тоже', 'себе', 'под', 'будет', 'ж', 'тогда',
    'кто', 'этот', 'того', 'потому', 'этого', 'какой', 'совсем', 'ним',
    'здесь', 'этом', 'один', 'почти', 'мой', 'тем', 'чтобы', 'нее',
    'сейчас', 'были', 'куда', 'зачем', 'всех', 'никогда', 'можно', 'при',
    'наконец', 'два', 'об', 'другой', 'хоть', 'после', 'над', 'больше',
    'тот', 'через', 'эти', 'нас', 'про', 'всего', 'них', 'какая', 'много',
    'разве', 'три', 'эту', 'моя', 'впрочем', 'хорошо', 'свою', 'этой',
    'перед', 'иногда', 'лучше', 'чуть', 'том', 'нельзя', 'такой', 'им',
    'более', 'всегда', 'конечно', 'всю', 'между',
})

WORD_RE = re.compile(r'[а-яёa-z0-9]{3,}', re.IGNORECASE | re.UNICODE)


def tokenize(text):
    """Слова текста без стоп-слов и в нижнем регистре."""
    words = WORD_RE.findall(text or '')
    return [w.lower() for w in words if w.lower() not in STOP_WORDS]


def _article_tokens(article):
    """Токены заголовка и тела статьи отдельно — заголовок важнее."""
    title_tokens = set(tokenize(article.title))
    body_tokens = set(tokenize(article.keywords))
    body_tokens |= set(tokenize(article.summary))
    return title_tokens, body_tokens


def find_related_articles(text, limit=5):
    """Статьи, похожие на заявку, по мере совпадения слов.

    Совпадение с заголовком статьи весит втрое больше, чем с
    ключевыми словами и кратким описанием. Возвращает список
    (article, score), отсортированный по убыванию.
    """
    request_tokens = set(tokenize(text))
    if not request_tokens:
        return []

    articles = KnowledgeArticle.objects.filter(published=True).select_related('category')
    results = []
    for article in articles:
        title_tokens, body_tokens = _article_tokens(article)
        if not title_tokens and not body_tokens:
            continue
        score = (3 * len(request_tokens & title_tokens)
                 + len(request_tokens & body_tokens))
        # Небольшой бонус за полное вхождение ключевой фразы в текст заявки.
        lowered = (text or '').lower()
        for keyword in article.keyword_list():
            if len(keyword) >= 5 and keyword in lowered:
                score += 1
        if score:
            results.append((article, score))

    results.sort(key=lambda pair: (-pair[1], pair[0].title))
    return results[:limit]
