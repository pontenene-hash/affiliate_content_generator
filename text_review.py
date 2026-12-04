"""Non-mutating text views for conservative Japanese editorial checks.

These views are only for finding review candidates, never for rewriting output,
certifying translations, medical accuracy or legal compliance.
"""
from html.parser import HTMLParser
import re
import unicodedata


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def review_text(value):
    """Decode entities and remove markup/format controls in a separate view."""
    text = unicodedata.normalize('NFKC', str(value or ''))
    parser = _VisibleText()
    parser.feed(text)
    parser.close()
    text = unicodedata.normalize('NFKC', ''.join(parser.parts))
    text = ''.join(c for c in text if unicodedata.category(c) != 'Cf'
                   and not '\ufe00' <= c <= '\ufe0f')
    # Formatting markers may split a Japanese word while displaying it joined.
    return re.sub(r'[*_`~]', '', text)


def prose_findings(value):
    """Flag Hangul in Japanese copy; quotes/names need human interpretation."""
    prose = re.sub(r'```.*?```', '', str(value or ''), flags=re.S)
    prose = re.sub(r'https?://[^\s<>\])]+', '', prose)
    visible = review_text(prose)
    matches = re.findall(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]+', visible)
    if not matches:
        return []
    return [{'code': 'unexpected_script', 'severity': 'block',
             'detail': list(dict.fromkeys(matches))[:10],
             'message': '日本語原稿にハングル文字があります。混入か、必要な引用・固有名詞かを確認してください',
             'action': '該当箇所を人が確認して修正してください。自動翻訳や一括削除は行いません'}]
