"""Narrow procedural-question recognition; never confirms a testimonial."""
import re


def procedural_question(quote, following):
    return bool(re.fullmatch(r'どのような点(?:に注意して)?(?:自ら)?確認すべきか', quote)
                and re.match(r'というヒント(?:の一つ)?', following))
