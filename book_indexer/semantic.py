"""Optional local page-level keyword extraction for the pdf2index print profile."""

import re

from .candidates import Candidate, WORD


DEFAULT_MODEL = "sentence-transformers/paraphrase-mpnet-base-v2"
ACRONYM = re.compile(r"\b([A-Z][A-Z0-9]{1,9})\s*\(([^()]{3,80})\)")


class PageKeywords:
    def __init__(self, model):
        try:
            from keybert import KeyBERT
            from sentence_transformers import SentenceTransformer
            from sklearn.feature_extraction.text import CountVectorizer
        except ImportError as error:
            raise RuntimeError('Install semantic support with python -m pip install ".[semantic]"') from error
        self.model = KeyBERT(model=SentenceTransformer(model, device="cpu"))
        self.vectorizers = [
            (CountVectorizer(preprocessor=str.casefold, tokenizer=WORD.findall, token_pattern=None, stop_words="english",
                             ngram_range=(size, size)), limit)
            for size, limit in ((1, 15), (2, 5))
        ]

    def __call__(self, lines):
        if not lines:
            return
        text = "\n".join(line.text for line in lines)
        evidence = {}
        for line in sorted(lines, key=lambda line: (line.review, line.source != "native")):
            words = list(WORD.finditer(line.text))
            for index, word in enumerate(words):
                evidence.setdefault(word[0].casefold(), (line, word[0]))
                if index:
                    previous = words[index - 1]
                    if line.text[previous.end():word.start()].isspace():
                        phrase = line.text[previous.start():word.end()]
                        evidence.setdefault(" ".join(phrase.casefold().split()), (line, phrase))
            for acronym, name in ACRONYM.findall(line.text):
                name = " ".join(name.split())
                if any(character.isalpha() for character in name):
                    yield line, Candidate(f"{name} ({acronym})", "keybert", "acronym expansion", 3)
                    yield line, Candidate(f"{acronym} ({name})", "keybert", "acronym expansion", 3)
        for vectorizer, limit in self.vectorizers:
            vocabulary = sorted(evidence.keys() & set(vectorizer.build_analyzer()(text)))
            if not vocabulary:
                continue
            vectorizer.set_params(vocabulary=vocabulary)
            for keyword, _ in self.model.extract_keywords(text, vectorizer=vectorizer, top_n=limit):
                match = evidence.get(keyword.casefold())
                if match:
                    line, term = match
                    yield line, Candidate(term, "keybert", "semantic page keyword", 2)
