import unittest
import app

class CoreTests(unittest.TestCase):
    def test_score_range(self):
        for title in ("Удалённая работа Python", "Офисный директор", "Подработка без опыта"):
            value, risk = app.score(title)
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, 100)

    def test_bad_url_not_saved(self):
        app.init_db()
        self.assertFalse(app.save("test", {"title":"x","url":"javascript:alert(1)"}))

if __name__ == "__main__":
    unittest.main()
