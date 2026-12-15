import tempfile
import unittest
from unittest.mock import patch
from app.db import db
from app.auth import issue, verify

class CoreTests(unittest.TestCase):
    def test_atomic_transactions(self):
        with tempfile.TemporaryDirectory() as path, patch.dict("os.environ",DB_PATH=path+"/data.db",DATABASE_URL=""):
            with db() as con:
                con.execute('CREATE TABLE x(id INTEGER PRIMARY KEY, label TEXT)')
                con.executemany("INSERT INTO x VALUES(?,?)",[(1,"x"),(2,"y")])
            with self.assertRaises(RuntimeError), db() as con:
                self.assertEqual(con.execute('UPDATE x SET label=? WHERE id=?',('z',2)).rowcount,1)
                raise RuntimeError
            with db() as con:
                self.assertEqual(con.execute("SELECT label FROM x WHERE id=?",(2,)).fetchone(),{"label":"y"})

    def test_token(self):
        token=issue("editor")
        self.assertEqual(verify(token),"editor")
        with self.assertRaises(ValueError):
            verify(token+"x")
        with self.assertRaises(ValueError):
            issue("root")
