"""Local session state; reveal tickets keep hidden titles off the client payload."""
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from src.config import data_dir


@contextmanager
def db():
    con=sqlite3.connect(data_dir('state')/'sessions.sqlite3',timeout=15)
    con.row_factory=sqlite3.Row
    con.executescript('''
    CREATE TABLE IF NOT EXISTS tickets (id TEXT PRIMARY KEY, session TEXT, mode TEXT, game_id TEXT,
      payload TEXT, revealed INTEGER DEFAULT 0, created TEXT);
    CREATE TABLE IF NOT EXISTS saved (session TEXT, mode TEXT, game_id TEXT, created TEXT,
      PRIMARY KEY(session,mode,game_id));
    CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT,
      mode TEXT, game_id TEXT, role TEXT, content TEXT, sources TEXT);
    ''')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def ticket_create(session,mode,game_id,payload):
    tid=secrets.token_urlsafe(24)
    with db() as con:
        con.execute('INSERT INTO tickets(id,session,mode,game_id,payload,created) VALUES(?,?,?,?,?,?)',
                    (tid,session,mode,game_id,json.dumps(payload,ensure_ascii=False),datetime.now(timezone.utc).isoformat()))
    return tid


def ticket_get(session,tid,reveal=False):
    with db() as con:
        row=con.execute('SELECT * FROM tickets WHERE id=? AND session=?',(tid,session)).fetchone()
        if not row:return None
        if reveal:
            con.execute('UPDATE tickets SET revealed=1 WHERE id=?',(tid,))
        result=dict(row);result['payload']=json.loads(result['payload'])
        if reveal:result['revealed']=1
        return result


def save(session,mode,gid):
    with db() as con:
        con.execute('INSERT OR IGNORE INTO saved VALUES(?,?,?,?)',(session,mode,gid,datetime.now(timezone.utc).isoformat()))


def saved(session):
    with db() as con:
        return [dict(r) for r in con.execute('SELECT * FROM saved WHERE session=? ORDER BY created DESC',(session,))]


def unsave(session,mode,gid):
    with db() as con:con.execute('DELETE FROM saved WHERE session=? AND mode=? AND game_id=?',(session,mode,gid))


def history(session,mode,gid):
    with db() as con:
        rows=con.execute('SELECT role,content,sources FROM messages WHERE session=? AND mode=? AND game_id=? ORDER BY id',(session,mode,gid)).fetchall()
        return [{**dict(r),'sources':json.loads(r['sources'])} for r in rows]


def add_exchange(session,mode,gid,question,answer,sources):
    with db() as con:
        con.execute('INSERT INTO messages(session,mode,game_id,role,content,sources) VALUES(?,?,?,?,?,?)',
                    (session,mode,gid,'user',question,'[]'))
        con.execute('INSERT INTO messages(session,mode,game_id,role,content,sources) VALUES(?,?,?,?,?,?)',
                    (session,mode,gid,'assistant',answer,json.dumps(sources,ensure_ascii=False)))
