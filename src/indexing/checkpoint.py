"""Persist paid document embeddings before handing them to the vector index."""
import hashlib
import json
import math
import sqlite3


class CheckpointEmbeddings:
    def __init__(self, delegate, path, signature):
        self.delegate, self.path, self.signature = delegate, path, signature
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector TEXT NOT NULL)')

    def key(self, text):
        return hashlib.sha256((self.signature + '\0' + text).encode()).hexdigest()

    def embed_documents(self, texts):
        keys = [self.key(text) for text in texts]
        with sqlite3.connect(self.path) as db:
            found = {key: json.loads(row[0]) for key in keys
                     if (row := db.execute('SELECT vector FROM vectors WHERE key=?', (key,)).fetchone())}
        missing = list(dict.fromkeys(key for key in keys if key not in found))
        if missing:
            lookup = dict(zip(keys, texts))
            vectors = self.delegate.embed_documents([lookup[key] for key in missing])
            if len(vectors) != len(missing) or any(not v or not all(math.isfinite(x) for x in v) for v in vectors):
                raise ValueError('Invalid embedding response; not checkpointed')
            with sqlite3.connect(self.path) as db:
                db.executemany('INSERT OR REPLACE INTO vectors VALUES (?,?)',
                               [(key, json.dumps(v)) for key, v in zip(missing, vectors)])
            found.update(zip(missing, vectors))
        return [found[key] for key in keys]

    def embed_query(self, text):
        return self.delegate.embed_query(text)
