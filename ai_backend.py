"""Local SbornikAI editing for the website and command-line check."""
from sbornik_ai import edit, model


def ai_status():
    try:
        model()
    except ValueError as exc:
        return {'ready': False, 'provider': 'sbornik', 'message': str(exc)}
    return {
        'ready': True,
        'provider': 'sbornik',
        'message': 'SbornikAI · Проверка опечаток, повторов и пробелов на этом сервере. '
                   'Проверьте исправления перед публикацией.',
    }


def ai_prepare(title, description):
    if len(description) > 10000:
        raise ValueError('Для ИИ сократите текст темы до 10000 символов или используйте обычный предпросмотр.')
    result = edit(title, title=True), edit(description)
    if len(result[0]) > 160 or len(result[1]) > 10000:
        raise ValueError('После обработки превышен лимит текста. Сократите исходный вариант.')
    return result
