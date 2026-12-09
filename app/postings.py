from collections import Counter
from itertools import chain
import re
import unicodedata

TERM = re.compile(r"[^\W_]+", re.UNICODE)


def terms(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    words = []
    for match in TERM.finditer(normalized):
        word = match.group()
        if any("\u3400" <= letter <= "\u9fff" for letter in word):
            words.extend(word)
            words.extend(a + b for a, b in zip(word, word[1:]))
        else:
            words.append(word[:60])
    return words


def surface(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return list(chain.from_iterable(surface(element) for element in value[:100]))
    return []


def document_terms(record):
    # Only searchable surface fields are indexed. ACL, workflow state and metadata remain private.
    parts = {"text", "title", "name", "summary", "aliases", "tags", "keywords"}
    tokens = chain.from_iterable(terms(part) for key in sorted(parts & record.keys())
                                 for part in surface(record[key]))
    return Counter(token for token in tokens if token.strip())


def build(db, generation, previous, rows):
    if previous is not None:
        db.execute(
            "INSERT INTO postings(generation,term,document_id,frequency) "
            "SELECT ?,p.term,p.document_id,p.frequency FROM postings AS p "
            "JOIN release_documents AS old ON old.generation=p.generation AND old.document_id=p.document_id "
            "JOIN release_documents AS new ON new.generation=? AND new.document_id=p.document_id "
            "AND old.sequence=new.sequence AND old.body=new.body WHERE p.generation=?",
            (generation, generation, previous),
        )
        reused = {row[0] for row in db.execute(
            "SELECT new.document_id FROM release_documents AS new "
            "JOIN release_documents AS old USING(document_id,sequence,body) "
            "WHERE new.generation=? AND old.generation=?", (generation, previous))}
    else:
        reused = set()
    db.executemany(
        "INSERT INTO postings VALUES (?,?,?,?)",
        ((generation, term, doc, count) for doc, _, record in rows if doc not in reused
         for term, count in document_terms(record).items()),
    )


def lookup(db, generation, query):
    vocabulary = sorted(set(terms(query)))[:48]
    if not vocabulary:
        return []
    placeholders = ",".join("?" for _ in vocabulary)
    return [row[0] for row in db.execute(
        f"SELECT document_id FROM postings WHERE generation=? AND term IN ({placeholders}) "
        "GROUP BY document_id ORDER BY COUNT(*) DESC, SUM(frequency) DESC, document_id LIMIT 250",
        (generation, *vocabulary))]
