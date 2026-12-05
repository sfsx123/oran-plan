import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from oranplan.execution import execute, results_match  # noqa: E402
from oranplan.meta_prompt import classify, cluster  # noqa: E402
from oranplan.retrieval import ICLRetriever, SchemaRetriever  # noqa: E402
from oranplan.schema import introspect  # noqa: E402
from oranplan.sql_agent import extract_sql  # noqa: E402


def make_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE singer (id INTEGER PRIMARY KEY, name TEXT, age INTEGER)")
    con.executemany("INSERT INTO singer VALUES (?,?,?)", [(1, "Ann", 30), (2, "Bob", 40)])
    con.commit()
    con.close()


class SmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "singer.sqlite")
        make_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_schema_and_retrieval(self):
        schema = introspect(self.db, "singer", sample_rows=2)
        self.assertEqual(schema.table_names, ["singer"])
        text = schema.format_schema()
        self.assertIn("TABLE singer", text)
        self.assertIn("Ann", text)
        retriever = SchemaRetriever(schema)
        self.assertEqual(retriever.retrieve("names of singers", 1), ["singer"])

    def test_execution_match(self):
        gold = execute(self.db, "SELECT name FROM singer")
        same = execute(self.db, "SELECT name FROM singer ORDER BY age DESC")
        diff = execute(self.db, "SELECT age FROM singer")
        self.assertTrue(results_match(gold, same))
        self.assertFalse(results_match(gold, diff))
        self.assertTrue(execute(self.db, "SELECT name FROM singer").ok)
        self.assertFalse(execute(self.db, "SELEC name FROM singer").ok)

    def test_extract_sql(self):
        self.assertEqual(
            extract_sql("here\n```sql\nSELECT 1;\n```\n"), "SELECT 1;"
        )
        self.assertEqual(extract_sql("SQL: SELECT 2"), "SELECT 2")

    def test_icl(self):
        examples = [
            {"id": "a", "db_id": "x", "question": "how many singers", "query": "SELECT count(*) FROM singer"},
            {"id": "b", "db_id": "y", "question": "list cities", "query": "SELECT city FROM city"},
        ]
        retriever = ICLRetriever(examples)
        got = retriever.retrieve("number of singers", 1)
        self.assertEqual(got[0]["id"], "a")

    def test_meta_cluster(self):
        records = [
            {"feedback": "percentage arithmetic is wrong", "question": "ratio?"},
            {"feedback": "假设条件处理错了", "question": "如果..."},
        ]
        clusters = cluster(records)
        self.assertIn("arithmetic", clusters)
        self.assertIn("hypothetical", clusters)
        self.assertEqual(classify({"error_type": "Custom"}), "custom")


if __name__ == "__main__":
    unittest.main()
