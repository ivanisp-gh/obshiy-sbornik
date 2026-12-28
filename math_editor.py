"""Markup for the optional, offline formula and annotation controls."""

import re

ASSETS = '''<link rel="stylesheet" href="/static/katex/katex.min.css">
<link rel="stylesheet" href="/static/notes.css">
<script defer src="/static/katex/katex.min.js"></script>
<script defer src="/static/blocks.js"></script><script defer src="/static/notes.js"></script>'''


EDITOR_ASSETS = """<script defer src="/static/rich/prosemirror.js"></script>
<script defer src="/static/rich/mathlive.min.js"></script>
<script defer src="/static/editor.js"></script>"""


def tools():
    formulas = [('sum','∑','Сумма'),('prod','∏','Произведение'),('int','∫','Интеграл'),
                ('frac','½','Дробь'),('sqrt','√','Корень'),('tex','ƒx','Своя формула')]
    palette = [('yellow','Жёлтый'),('mint','Зелёный'),('blue','Голубой'),('pink','Розовый')]
    operators = ''.join(f'<button type="button" data-op="{key}" aria-label="{label}" title="{label}">{symbol}</button>'
                        for key,symbol,label in formulas)
    colors = ''.join(f'<button type="button" data-wrap="{key}" aria-label="{label} маркер" title="{label} маркер">'
                     f'<span class="ink-{key}"></span></button>' for key,label in palette)
    return f'''<label id="note-label" for="note-text">Текст конспекта</label>
    <div class="notebook">
      <div class="note-tools" role="group" aria-label="Формулы и выделение">
        <div class="operators">{operators}</div>
        <div class="markers">{colors}
          <button type="button" data-wrap="box">Рамка</button>
          <button type="button" data-wrap="clear" title="Снять выделение" aria-label="Снять выделение">Снять</button>
        </div>
      </div>
      <div id="formula-actions" hidden>
        <button type="button" id="infinite">∞ Бесконечность</button>
        <button type="button" id="primes">По простым числам</button>
        <button type="button" id="delete-math">Удалить формулу</button>
        <button type="button" id="finish-math">Готово</button>
      </div>
      <div id="tool-status" role="status"></div>
      <div id="composition"></div>'''


END = '''</div>'''


def excerpt(content):
    """Keep raw annotation and equation markup out of the list of materials."""
    part = re.sub(r'\[/?(?:yellow|mint|blue|pink|box)\]', '', re.sub(r'\[embed:[^\]]*\]', ' [вставка] ',content)[:2400])
    part = re.sub(r'\$\$.*?(?:\$\$|$)|\\\(.*?(?:\\\)|$)', ' [формула] ', part, flags=re.S)
    return ' '.join(part.split())[:150]
