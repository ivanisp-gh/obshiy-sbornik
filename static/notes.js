'use strict';

function typeset(node, source, display) {
    if (!source.trim() || source.length > 2000) return false;
    try {
        katex.render(source, node, {
            displayMode: display, trust: false, throwOnError: true,
            maxSize: 10, maxExpand: 300, strict: 'ignore'
        });
        return true;
    } catch {
        return false;
    }
}

function renderNote(container, text) {
    const fragment = document.createDocumentFragment();
    const stack = [{node: fragment}];
    const tokens = /\[embed:[a-zA-Z0-9+/=]+\]|\\\(|\\\)|\$\$|\[(\/?)(yellow|mint|blue|pink|box)\]|\x60{3}|~~~/g;
    let cursor = 0;
    let match;
    let formulas = 0;
    while ((match = tokens.exec(text))) {
        const parent = stack.at(-1).node;
        const [token, closing, color] = match;
        parent.append(text.slice(cursor, match.index));
        cursor = tokens.lastIndex;
        if (token.startsWith('[embed:')) {
            parent.append(blockDOM(token));
            continue;
        }
        if (color) {
            if (closing && color === stack.at(-1).color) {
                stack.pop();
            } else if (!closing && stack.length < 10) {
                const span = document.createElement('span');
                span.className = 'ink-' + color;
                parent.append(span);
                stack.push({node: span, color});
            } else {
                parent.append(token);
            }
            continue;
        }
        const formula = token === '$$' || token === '\\(';
        const endToken = token === '\\(' ? '\\)' : token;
        const end = text.indexOf(endToken, cursor);
        if (end < 0 || token === '\\)') {
            parent.append(token);
            continue;
        }
        const source = text.slice(cursor, end);
        const block = token === '$$';
        const span = document.createElement('span');
        if (formula && ++formulas <= 200 && typeset(span, source, block)) {
            span.dataset.latex = source;
            span.className = block ? 'equation-block' : 'equation-inline';
            parent.append(span);
        } else {
            parent.append(text.slice(match.index, end + endToken.length));
        }
        cursor = tokens.lastIndex = end + endToken.length;
    }
    stack.at(-1).node.append(text.slice(cursor));
    container.replaceChildren(fragment);
}

for (const note of document.querySelectorAll('.preview')) {
    note.classList.add('rich-note');
    renderNote(note, note.textContent);
}
