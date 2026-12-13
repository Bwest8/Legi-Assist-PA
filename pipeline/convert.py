"""OpenDocument-first bill conversion with a best-effort PDF fallback."""
from functools import lru_cache
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from .download import LIMIT

NS = {key: 'urn:oasis:names:tc:opendocument:xmlns:'+name+':1.0' for key,name in
      [('t','text'), ('s','style'), ('o','office'), ('d','drawing'),
       ('a','table'), ('f','xsl-fo-compatible')]}


def tag(name):
    key, local = name.split(':')
    return '{'+NS[key]+'}'+local


SKIP = {tag(x) for x in ['d:frame','t:tracked-changes','o:annotation','t:note','t:sequence-decls']}
FLAGS = {tag('s:text-line-through-style'):'strike',tag('s:text-underline-style'):'insert',
         tag('f:text-transform'):'transform'}


def odt_text(data):
    if not data.startswith(b'PK'):
        raise ValueError('Expected an OpenDocument ZIP')
    with ZipFile(BytesIO(data)) as z:
        if 'content.xml' not in z.namelist():
            raise ValueError('Missing content.xml')
        def read(name):
            if z.getinfo(name).file_size > LIMIT:
                raise ValueError('Oversized XML member')
            xml = z.read(name)
            if b'<!DOCTYPE' in xml:
                raise ValueError('Unexpected XML doctype')
            return ET.fromstring(xml)
        roots = [read('styles.xml')] if 'styles.xml' in z.namelist() else []
        doc = read('content.xml')
    styles = {}
    for root in [*roots,doc]:
        for style in root.iter(tag('s:style')):
            family = style.get(tag('s:family'))
            props = style.find(tag('s:text-properties'))
            flags = {FLAGS[k]:v for k,v in props.items() if k in FLAGS} if props is not None else {}
            styles[family,style.get(tag('s:name'))] = style.get(tag('s:parent-style-name')),flags

    @lru_cache(None)
    def resolve(family, name):
        seen, layers = set(), []
        while name and name not in seen:
            seen.add(name)
            name, layer = styles.get((family,name), (None,{}))
            layers.append(layer)
        return {key:value for layer in reversed(layers) for key,value in layer.items()}

    body = doc.find('o:body/o:text', NS)
    if body is None:
        raise ValueError('Missing ODT body')
    runs = []

    def emit(value, flags):
        if not value:
            return
        if flags.get('transform') == 'uppercase':
            value = value.upper()
        mark = 'strike' if flags.get('strike','none') != 'none' else (
            'insert' if flags.get('insert','none') != 'none' else '')
        if runs and runs[-1][0] == mark:
            runs[-1][1].append(value)
        else:
            runs.append((mark,[value]))

    def walk(node, flags):
        name = node.tag
        if name in SKIP or node.get(tag('t:display')) == 'none':
            return
        para = name in (tag('t:p'),tag('t:h'))
        style = node.get(tag('t:style-name'))
        if style:
            flags = flags | resolve('paragraph' if para else 'text', style)
        if name == tag('t:s'):
            emit(' '*min(10000,int(node.get(tag('t:c'),'1'))), flags)
        elif name == tag('t:tab'):
            emit(' ',flags)
        elif name == tag('t:line-break'):
            emit('\n',flags)
        elif name == tag('a:table-row'):
            cells = []
            for cell in node:
                if cell.tag in (tag('a:table-cell'),tag('a:covered-table-cell')):
                    start = len(runs)
                    # Keep cell content isolated from previous text runs.
                    runs.append(('',[]))
                    walk(cell, flags)
                    cells.append(render(runs[start:]).strip())
                    del runs[start:]
            emit(' | '.join(cells)+'\n', {})
        else:
            emit(node.text, flags)
            for child in node:
                walk(child, flags)
                emit(child.tail, flags)
            if para:
                emit('\n',{})

    def render(parts):
        wrappers = {'strike':('~~','~~'), 'insert':('<ins>','</ins>'),'':('','')}
        return ''.join(wrappers[k][0]+''.join(v)+wrappers[k][1] for k,v in parts)

    walk(body,{})
    result = render(runs).strip()
    if not result:
        raise ValueError('Empty bill')
    return result


def get_struck_word_rects(page, height_threshold=1.5):
    lines = []
    for drawing in page.get_drawings():
        for item in drawing.get('items', []):
            if item[0] == 'l' and 's' in drawing.get('type',''):
                a,b = item[1:3]
                if abs(a.y-b.y) < .6 and abs(a.x-b.x) > 2:
                    lines.append((min(a.x,b.x),max(a.x,b.x),(a.y+b.y)/2))
            elif item[0] == 're':
                rect = item[1]
                if 0 < rect.height <= height_threshold and rect.width > 2*rect.height:
                    lines.append((rect.x0,rect.x1,(rect.y0+rect.y1)/2))
    return {(x,y,r,b) for x,y,r,b,*_ in page.get_text('words')
            if any(y+.25*(b-y) <= mid <= y+.72*(b-y) and left <= (x+r)/2 <= right
                   for left,right,mid in lines)}


def pdf_page_to_markdown(page, include_struck: bool = True) -> str:
    """
    Converts a PDF page to Markdown text, handling strikethroughs.

    Args:
        page: The pymupdf.Page object to convert.
        include_struck: If True, include struck text wrapped in '~~'.
                        If False, omit struck text.

    Returns:
        A string containing the Markdown representation of the page.
    """
    struck_rects = get_struck_word_rects(page)
    words = page.get_text("words") # (x0, y0, x1, y1, word, block_no, line_no, word_no)

    if not words:
        return ""

    # Snap near-aligned text to the same baseline. Keep original coordinates
    # for comparing against the vector drawings, then restore reading order.
    rows = {}
    for word in sorted(words, key=lambda w:w[1]):
        y = word[1]
        if not rows or y - baseline >= 3:
            baseline = y
        rows.setdefault(baseline, []).append((*word, tuple(word[:4])))
    words = [(word[0], baseline, *word[2:]) for baseline, row in rows.items()
             for word in sorted(row,key=lambda w:w[0])]

    markdown_output = []
    current_line = ""
    last_y0 = words[0][1] # Y-coordinate of the first word
    last_x1 = words[0][0] # X-coordinate to track horizontal spacing

    # Define a threshold for detecting line breaks (adjust as needed)
    # A bit more than typical line spacing
    line_break_threshold = 10

    for i, word_data in enumerate(words):
        x0, y0, x1, y1, word_text, _, _, _, word_rect = word_data

        # Check for line break based on vertical distance
        if y0 > last_y0 + line_break_threshold:
            markdown_output.append(current_line.strip())
            current_line = ""
            # Add extra newline for larger gaps (potential paragraph break)
            if y0 > last_y0 + line_break_threshold * 2:
                 markdown_output.append("") # Add blank line
            last_x1 = x0 # Reset horizontal position for new line

        # Add space if it's not the start of a line and there's a gap
        if current_line and x0 > last_x1 + 2: # Add space if gap > 2 points
             current_line += " "

        is_struck = word_rect in struck_rects

        if is_struck:
            if include_struck:
                current_line += f"~~{word_text}~~"
            else:
                # Omit the word - effectively adds nothing to current_line
                pass
        else:
            current_line += word_text

        last_y0 = y0
        last_x1 = x1 # Update the end position of the last added word/strikeout

        # Handle the last word/line
        if i == len(words) - 1:
            markdown_output.append(current_line.strip())


    return "\n".join(markdown_output)


def pdf_text(data, *, note=False):
    import pymupdf
    if b'%PDF-' not in data[:1024]:
        raise ValueError('Not a PDF')
    with pymupdf.open(stream=data, filetype='pdf') as doc:
        pages = [p.get_text() if note else pdf_page_to_markdown(p) for p in doc]
    if not any(p.strip() for p in pages):
        raise ValueError('PDF has no extractable text')
    return '\n\n'.join(f'Page {i}\n{p.strip()}' for i,p in enumerate(pages,1))
