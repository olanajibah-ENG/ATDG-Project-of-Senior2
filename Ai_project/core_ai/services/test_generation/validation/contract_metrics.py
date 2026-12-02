import ast
import io
import re
import tokenize

from ..prompts.repair import normalize_contract_text
from .validator import _test_functions


def contract_metrics(code, context):
    doc = normalize_contract_text(((context or {}).get("unit") or {}).get("docstring"))
    functions = _test_functions(ast.parse(code))
    quotes = []
    tests_without_contract = 0
    comments = [token for token in tokenize.generate_tokens(io.StringIO(code).readline)
                if token.type == tokenize.COMMENT]
    for function in functions:
        test_quotes = []
        for comment in comments:
            if function.lineno < comment.start[0] <= function.end_lineno:
                match = re.fullmatch(r'#\s*contract:\s*["“](.*?)["”]\s*', comment.string)
                if match:
                    test_quotes.append(normalize_contract_text(match[1]))
        tests_without_contract += not test_quotes
        quotes.extend(test_quotes)
    matched = sum(bool(quote) and quote in doc for quote in quotes)
    return {
        "contract_quote_rate": matched / len(quotes) if doc and quotes else None,
        "contract_quotes": len(quotes),
        "matched_contract_quotes": matched,
        "tests_without_contract": tests_without_contract,
    }
