import tempfile
import unittest
from pathlib import Path
import sales

class SalesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=str(Path(self.tmp.name)/"test.db")
        sales.init(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lead_and_status(self):
        lead_id=sales.add_lead(self.db,{"company":"Тест","need":"бот"})
        self.assertEqual(sales.list_leads(self.db)[0]["id"],lead_id)
        sales.update_lead(self.db,{"id":lead_id,"status":"contacted"})
        self.assertEqual(sales.list_leads(self.db)[0]["status"],"contacted")

    def test_proposal(self):
        text=sales.proposal({"company":"Иван","need":"обработка заявок"})
        self.assertIn("обработка заявок",text)
        self.assertIn("Иван",text)

    def test_company_required(self):
        with self.assertRaises(ValueError):
            sales.add_lead(self.db,{})

if __name__=="__main__":
    unittest.main()
