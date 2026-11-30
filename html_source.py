"""Decode official HTML bytes without Requests' implicit Latin-1 default."""
from email.message import Message

from bs4 import BeautifulSoup


def response_html(response):
    header = Message()
    header['content-type'] = response.headers.get('Content-Type', '')
    declared = header.get_content_charset()
    if declared == 'windows-31j':
        declared = 'cp932'
    content = response.content
    if declared:
        # Honor an actual HTTP declaration, never response.encoding: Requests
        # sets ISO-8859-1 even when the server did not declare a charset.
        try:
            content = content.decode(declared, errors='strict')
        except (LookupError, UnicodeError) as exc:
            raise ValueError('公式HTMLの文字コードを確認できません') from exc
    soup = BeautifulSoup(content, 'html.parser')
    if soup.contains_replacement_characters:
        raise ValueError('公式HTMLの文字コードを確認できません')
    return soup
