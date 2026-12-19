"""Import, replay and safety regressions for SQLite and structured files."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from core.cleaner import DataCleaner
from core.code_generator import generate_python_code
from core.data_loader import DataLoader, ImportOptions
from core.jobs import OperationCancelled
from core.join_preview import KEY_LIMIT_PER_SIDE, preview_workspace_query
from core.mysql_dump import load_mysql_dump


class StructuredSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.database = self.directory / "örnek #veri.db"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript(
                'CREATE TABLE "satış rakamı" (id INTEGER PRIMARY KEY, code TEXT, net REAL);'
                'INSERT INTO "satış rakamı" VALUES (1, "00123", 14), (2, "00456", 28);'
                'CREATE VIEW "özet" AS SELECT SUM(net) AS net FROM "satış rakamı";'
            )

    def assert_script_replays(self, result):
        namespace = {}
        exec(generate_python_code([], result), namespace)
        pd.testing.assert_frame_equal(result.df, namespace["load_data"](result.file_path))

    def test_sqlite_select_and_views(self):
        preview = DataLoader.load_file(str(self.database), nrows=1)
        self.assertEqual(preview.df["code"].tolist(), ["00123"])
        self.assertEqual(preview.sheet_names, ["satış rakamı", "özet"])
        summary = DataLoader.load_file(str(self.database), sheet_name="özet")
        self.assertEqual(summary.df["net"].tolist(), [42.0])
        self.assert_script_replays(summary)
        query = ImportOptions(sql_query='WITH s AS (SELECT * FROM "satış rakamı") SELECT net FROM s WHERE id=2;')
        result = DataLoader.load_file(str(self.database), options=query)
        self.assertEqual(result.df["net"].tolist(), [28.0])
        self.assert_script_replays(result)

    def test_sql_file_in_memory_or_as_a_query(self):
        dump = self.directory / "veri.sql"
        with closing(sqlite3.connect(self.database)) as connection:
            dump.write_text("PRAGMA foreign_keys=OFF;\n" + "\n".join(connection.iterdump()), encoding="utf-8")
        loaded = DataLoader.load_file(str(dump), sheet_name="satış rakamı")
        self.assertEqual(loaded.df["code"].tolist(), ["00123", "00456"])
        self.assert_script_replays(loaded)

        sql = self.directory / "sorgu.sql"
        sql.write_text('SELECT net FROM "satış rakamı" WHERE id=1;', encoding="utf-8-sig")
        options = ImportOptions(sqlite_database=str(self.database))
        result = DataLoader.load_file(str(sql), options=options)
        self.assertEqual(result.df["net"].tolist(), [14.0])
        self.assert_script_replays(result)

    def test_mysql_dump_tables_literal_rows_and_replay(self):
        dump = self.directory / "otomobiller.sql"
        dump.write_text(
            """-- Adminer MySQL dump
SET NAMES utf8mb4;
DROP TABLE IF EXISTS `otomobiller`;
CREATE TABLE `otomobiller` (
  `id` BIGINT AUTO_INCREMENT,
  `isim` VARCHAR(100) COLLATE utf8_turkish_ci NOT NULL,
  `kod` VARCHAR(8),
  `fiyat` DECIMAL(24,2),
  `etiket` ENUM('A,B', 'C'),
  `resim` BLOB,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
LOCK TABLES `otomobiller` WRITE;
/*!40000 ALTER TABLE `otomobiller` DISABLE KEYS */;
INSERT INTO `otomobiller` (`isim`,`id`,`kod`,`fiyat`,`etiket`,`resim`) VALUES
('İstanbul; O\\'Brien', 9007199254740993, '00123', 1234567890123456789012.34, 'A,B', 0x0102),
('İkinci ''Kayıt''', NULL, 'NA', NULL, 'C', NULL);
UNLOCK TABLES;
CREATE TABLE IF NOT EXISTS `boş tablo` (`değer` INT) ENGINE=InnoDB;
""",
            encoding="utf-8-sig",
        )
        result = DataLoader.load_file(str(dump), "otomobiller")
        self.assertEqual(result.sql_dialect, "mysql")
        self.assertEqual(result.sheet_names, ["boş tablo", "otomobiller"])
        self.assertEqual(result.df["isim"].tolist(), ["İstanbul; O'Brien", "İkinci 'Kayıt'"])
        self.assertEqual(result.df["kod"].tolist(), ["00123", "NA"])
        self.assertEqual(result.df.loc[0, "id"], 9007199254740993)
        self.assertTrue(pd.isna(result.df.loc[1, "id"]))
        self.assertEqual(result.df.loc[0, "fiyat"], "1234567890123456789012.34")
        self.assertEqual(result.df.loc[0, "resim"], b"\x01\x02")
        preview = DataLoader.load_file(str(dump), "otomobiller", nrows=1)
        self.assertEqual(preview.df.shape, (1, 6))
        self.assertEqual(preview.df.loc[0, "id"], result.df.loc[0, "id"])
        selected = DataLoader.load_file(str(dump), options=ImportOptions(
            sql_query="SELECT COUNT(*) AS total FROM otomobiller"
        ))
        self.assertEqual(selected.df["total"].tolist(), [2])
        self.assert_script_replays(result)

    def test_mysql_dump_rejects_non_literal_data_statements(self):
        dump = self.directory / "unsupported.sql"
        header = "-- MySQL dump\nCREATE TABLE `products` (`id` INT) ENGINE=InnoDB;\n"
        for statement in (
            "INSERT INTO products VALUES (ABS(1));",
            "INSERT INTO products SELECT 1;",
            "CREATE PROCEDURE prepare_data() SELECT 1;",
        ):
            with self.subTest(statement=statement):
                dump.write_text(header + statement, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "MySQL veri dökümü okunamadı"):
                    DataLoader.load_file(str(dump))

    def test_phpmyadmin_dump_with_multiple_tables_and_deferred_indexes(self):
        dump = self.directory / "magaza.sql"
        dump.write_text(
            """-- phpMyAdmin SQL Dump
START TRANSACTION;
CREATE TABLE `urunler` (`id` int(11) NOT NULL, `ad` varchar(100)) ENGINE=InnoDB;
CREATE TABLE `siparisler` (`id` int(11) NOT NULL, `urun_id` int(11) NOT NULL) ENGINE=InnoDB;
CREATE TABLE `taslak` (`id` int(11) NOT NULL) ENGINE=InnoDB;
INSERT INTO `urunler` VALUES (1,'Çanta'),(2,'Cüzdan');
INSERT INTO `siparisler` VALUES (41,2),(42,1);
ALTER TABLE `urunler` ADD PRIMARY KEY (`id`);
ALTER TABLE `siparisler` ADD PRIMARY KEY (`id`), ADD KEY `urun` (`urun_id`);
ALTER TABLE `siparisler` MODIFY `id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=43;
ALTER TABLE `siparisler` ADD CONSTRAINT `fk_urun` FOREIGN KEY (`urun_id`) REFERENCES `urunler` (`id`);
COMMIT;
""",
            encoding="utf-8",
        )
        products = DataLoader.load_file(str(dump), "urunler")
        self.assertEqual(products.sheet_names, ["siparisler", "taslak", "urunler"])
        self.assertEqual(products.df["ad"].tolist(), ["Çanta", "Cüzdan"])
        orders = DataLoader.load_file(str(dump), "siparisler")
        self.assertEqual(orders.df["id"].tolist(), [41, 42])
        empty = DataLoader.load_file(str(dump), "taslak")
        self.assertEqual(empty.df.shape, (0, 1))
        self.assert_script_replays(orders)

    def test_mysql_batch_reads_only_selected_tables_from_one_import(self):
        dump = self.directory / "toplu.sql"
        dump.write_text(
            "-- MySQL dump\n"
            "CREATE TABLE products (code varchar(12)) ENGINE=InnoDB;\n"
            "INSERT INTO products VALUES ('00123');\n"
            "CREATE TABLE orders (amount int) ENGINE=InnoDB;\n"
            "INSERT INTO orders VALUES (3),(8);\n"
            "CREATE TABLE draft (id int) ENGINE=InnoDB;\n",
            encoding="utf-8",
        )
        with patch("core.structured_source.load_mysql_dump", wraps=load_mysql_dump) as parse:
            results = DataLoader.load_mysql_tables(str(dump), {
                "products": ImportOptions(column_types={"code": "number"}),
                "draft": ImportOptions(),
            })
        self.assertEqual(parse.call_count, 1)
        self.assertEqual([result.sheet_name for result in results], ["products", "draft"])
        self.assertEqual(results[0].df["code"].tolist(), [123])
        self.assertEqual(results[1].df.shape, (0, 1))
        self.assertEqual(results[0].sheet_names, ["draft", "orders", "products"])
        with self.assertRaisesRegex(ValueError, "Table not found: unknown"):
            DataLoader.load_mysql_tables(str(dump), {"products": ImportOptions(), "unknown": ImportOptions()})

    def test_join_summary_counts_mysql_composite_keys_and_nulls_before_filters(self):
        dump = self.directory / "composite.sql"
        dump.write_text(
            "-- MySQL dump\n"
            "CREATE TABLE a (region varchar(10), code int) ENGINE=InnoDB;\n"
            "CREATE TABLE b (region varchar(10), code int) ENGINE=InnoDB;\n"
            "INSERT INTO a VALUES ('EU',1),('EU',1),('EU',2),('US',1),('EU',NULL),(NULL,3);\n"
            "INSERT INTO b VALUES ('EU',1),('EU',1),('EU',1),('US',1),('US',1),('EU',3),('EU',NULL),(NULL,3);\n",
            encoding="utf-8",
        )
        tables = {result.sheet_name: result.df for result in DataLoader.load_mysql_tables(
            str(dump), {"a": ImportOptions(), "b": ImportOptions()},
        )}
        query = (
            "SELECT l.region FROM a AS l LEFT JOIN b r "
            "ON ((l.region=r.region) AND (r.code=l.code)) WHERE l.region='US' LIMIT 1"
        )
        frame, (left, right), unsupported = preview_workspace_query(tables, query, 1)
        self.assertFalse(unsupported)
        self.assertEqual(frame["region"].tolist(), ["US"])
        self.assertEqual((left.unmatched_rows, right.unmatched_rows), (3, 3))
        self.assertEqual((left.multiple_keys, right.multiple_keys), (2, 1))
        self.assertEqual(
            [(row.values, row.source_rows, row.matches_per_row) for row in left.examples],
            [(("EU", 1), 2, 3), (("US", 1), 1, 2)],
        )
        self.assertEqual(
            [(row.values, row.source_rows, row.matches_per_row) for row in right.examples],
            [(("EU", 1), 3, 2)],
        )
        _, sides, _ = preview_workspace_query(tables, "SELECT * FROM a JOIN b USING (region, code)", 1)
        self.assertEqual(sides[0].examples, left.examples)

    def test_join_summary_limits_key_list_and_keeps_unsupported_preview(self):
        count = KEY_LIMIT_PER_SIDE + 3
        tables = {
            "a": pd.DataFrame({"key": range(count)}),
            "b": pd.DataFrame({"key": list(range(count)) * 2}),
        }
        _, (left, right), unsupported = preview_workspace_query(
            tables, "SELECT * FROM a INNER JOIN b ON a.key = b.key", 1,
        )
        self.assertFalse(unsupported)
        self.assertEqual(left.multiple_keys, count)
        self.assertEqual(len(left.examples), KEY_LIMIT_PER_SIDE)
        self.assertEqual(right.multiple_keys, 0)
        frame, sides, unsupported = preview_workspace_query(
            tables, "SELECT * FROM a JOIN b ON a.key < b.key", 1,
        )
        self.assertEqual(len(frame), 1)
        self.assertFalse(sides)
        self.assertTrue(unsupported)

    def test_sql_execution_cannot_modify_or_attach_files(self):
        future = self.directory / "not-created.db"
        for query in (
            'DELETE FROM "satış rakamı" RETURNING *',
            "PRAGMA query_only = OFF",
            "SELECT 1; SELECT 2;",
            f"ATTACH DATABASE '{future.as_posix()}' AS external",
        ):
            with self.subTest(query=query), self.assertRaises(ValueError):
                DataLoader.load_file(str(self.database), options=ImportOptions(sql_query=query))
        attack = self.directory / "external.sql"
        attack.write_text(f"ATTACH DATABASE '{future.as_posix()}' AS external;", encoding="utf-8")
        with self.assertRaises(ValueError):
            DataLoader.load_file(str(attack))
        self.assertFalse(future.exists())
        self.assertEqual(len(DataLoader.load_file(str(self.database)).df), 2)

    def test_sql_query_can_be_cancelled(self):
        def cancel():
            raise OperationCancelled()

        options = ImportOptions(sql_query=(
            "WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<100000) "
            "SELECT SUM(n) FROM seq"
        ))
        with self.assertRaises(OperationCancelled):
            DataLoader.load_file(str(self.database), options=options, checkpoint=cancel)

    def test_open_table_sql_step_is_replayable(self):
        csv = self.directory / "satış.csv"
        csv.write_text("category,total\nA,2\nA,4\nB,9\n", encoding="utf-8")
        source = DataLoader.load_file(str(csv))
        sql = "SELECT category, SUM(total) AS total FROM veri GROUP BY category ORDER BY category"
        step = {"action": "sql_query", "params": {"query": sql}}
        result, metadata = DataCleaner.apply_step(source.df, step)
        self.assertTrue(metadata["changed"])
        self.assertEqual(result["total"].tolist(), [6, 9])
        namespace = {}
        exec(generate_python_code([step], source), namespace)
        pd.testing.assert_frame_equal(result, namespace["clean_data"](namespace["load_data"](str(csv))))
        with self.assertRaises(ValueError):
            DataCleaner.apply_step(source.df, {"action": "sql_query", "params": {"query": "DELETE FROM veri"}})

    def test_json_json_lines_and_parquet_preserve_nested_data(self):
        json_path = self.directory / "data.json"
        json_path.write_text('[{"code":"00123","meta":{"active":true}},{"code":"00456","meta":{"active":false}}]',
                             encoding="utf-8")
        jsonl_path = self.directory / "data.ndjson"
        jsonl_path.write_text('{"code":"00123"}\n\n{"code":"00456"}\n', encoding="utf-8")
        parquet_path = self.directory / "data.parquet"
        pd.DataFrame({"code": ["00123", "00456"], "tags": [["a", "b"], ["c"]]}).to_parquet(parquet_path)
        for path in (json_path, jsonl_path, parquet_path):
            with self.subTest(path=path):
                result = DataLoader.load_file(str(path))
                preview = DataLoader.load_file(str(path), nrows=1)
                pd.testing.assert_frame_equal(preview.df, result.df.head(1))
                self.assertEqual(result.df["code"].tolist(), ["00123", "00456"])
                self.assert_script_replays(result)
        self.assertEqual(DataLoader.load_file(str(parquet_path)).df["tags"].iloc[0], '["a", "b"]')
