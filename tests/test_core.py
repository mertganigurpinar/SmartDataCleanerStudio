"""Regression test suite for Smart Data Cleaner & Auto-EDA Studio core logic.

Run with:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np
import pandas as pd

from core.analyzer import DataAnalyzer, interpret_correlation, is_identifier_like
from core.cleaner import DataCleaner, PipelineManager
from core.code_generator import generate_python_code
from core.data_loader import DataLoader, ImportOptions
from core.jobs import OperationCancelled, matching_rows, write_atomic, write_csv, write_xlsx
from core.recipe_manager import (
    execute_validated_recipe,
    load_recipe,
    save_recipe,
    validate_recipe,
)


def make_messy_frame(n: int = 140, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(
        {
            "Kimlik": np.arange(1, n + 1),
            "Şehir": rng.choice(["İstanbul", " Ankara ", "İzmir", "Şanlıurfa"], size=n),
            "Yaş": rng.normal(35, 8, size=n).round(1),
            "Maaş": (rng.lognormal(10.5, 0.4, size=n)).round(2),
            "Puan": rng.normal(7, 1.2, size=n).round(2),
            "Ülke": ["Türkiye"] * n,
        }
    )
    df.loc[[3, 40], "Maaş"] = [950000.0, 880000.0]
    df.loc[[5, 17, 60, 90], "Maaş"] = np.nan
    df.loc[[8, 33], "Yaş"] = np.nan
    df.loc[[11, 70], "Puan"] = np.nan
    df.loc[[2, 50], "Şehir"] = np.nan
    return pd.concat([df, df.iloc[[0, 1, 2]]], ignore_index=True)


class LoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name: str) -> str:
        return os.path.join(self.tmp.name, name)

    def test_utf8_not_corrupted_at_sample_boundary(self) -> None:
        rows = "id;ad;şehir\n" + "".join(f"{i};Çağrı Şükrü;İstanbul Ğ\n" for i in range(40000))
        p = self.path("big.csv")
        with open(p, "wb") as f:
            f.write(rows.encode("utf-8"))
        res = DataLoader.load_file(p)
        self.assertEqual(res.encoding, "utf-8")
        self.assertEqual(res.df["ad"].iloc[0], "Çağrı Şükrü")

    def test_turkish_legacy_encodings(self) -> None:
        text = "isim,ücret\nÇağrı,1\nŞeyma,2\nÖmer,3\nIğdır,4\n"
        for enc in ("cp1254", "iso-8859-9"):
            p = self.path(f"{enc}.csv")
            with open(p, "wb") as f:
                f.write(text.encode(enc))
            res = DataLoader.load_file(p)
            self.assertEqual(list(res.df["isim"]), ["Çağrı", "Şeyma", "Ömer", "Iğdır"], enc)

    def test_utf8_sig_and_tab_delimiter(self) -> None:
        p = self.path("t.csv")
        with open(p, "wb") as f:
            f.write("a\tb\n1\t2\n".encode("utf-8-sig"))
        res = DataLoader.load_file(p)
        self.assertEqual((res.encoding, res.delimiter), ("utf-8-sig", "\t"))

    def test_decimal_comma_columns_become_numeric(self) -> None:
        p = self.path("dec.csv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("ad;maas;oran;kod\nAli;1.234,50;0,5;A1\nVeli;2.000,00;0,7;B2\nAyşe;980,25;;C3\n")
        res = DataLoader.load_file(p)
        self.assertEqual(sorted(res.decimal_comma_columns), ["maas", "oran"])
        self.assertAlmostEqual(res.df["maas"].iloc[0], 1234.5)
        self.assertAlmostEqual(res.df["oran"].iloc[1], 0.7)
        self.assertTrue(pd.isna(res.df["oran"].iloc[2]))
        self.assertFalse(pd.api.types.is_numeric_dtype(res.df["kod"]))

    def test_infinite_values_become_missing(self) -> None:
        p = self.path("inf.csv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("a,b\n1,2\ninf,3\n4,5\n")
        res = DataLoader.load_file(p)
        self.assertTrue(res.infinite_replaced)
        self.assertTrue(pd.isna(res.df["a"].iloc[1]))

    def test_empty_file_gives_friendly_error(self) -> None:
        p = self.path("empty.csv")
        open(p, "wb").close()
        with self.assertRaises(ValueError):
            DataLoader.load_file(p)

    def test_extra_csv_fields_do_not_disappear_silently(self) -> None:
        path = self.path("ragged.csv")
        for contents in ("a,b\n1,2\n3,4,5\n", "a,b\n1,2,3\n4,5,6\n"):
            with self.subTest(contents=contents):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(contents)
                with self.assertRaisesRegex(ValueError, "CSV yapısı geçersiz"):
                    DataLoader.load_file(path)

    def test_utf32_bom_and_quoted_multiline_values(self) -> None:
        path = self.path("multiline.csv")
        with open(path, "w", encoding="utf-32", newline="") as f:
            f.write('kimlik;not\n1;"İlk satır\nİkinci satır, virgül"\n2;son\n')
        load = DataLoader.load_file(path)
        self.assertEqual((load.encoding, load.delimiter), ("utf-32", ";"))
        self.assertEqual(load.df["not"].iloc[0], "İlk satır\nİkinci satır, virgül")

    def test_multi_sheet_excel(self) -> None:
        p = self.path("m.xlsx")
        with pd.ExcelWriter(p, engine="openpyxl") as w:
            pd.DataFrame({"a": [1, 2]}).to_excel(w, sheet_name="Satışlar", index=False)
            pd.DataFrame({"b": [3]}).to_excel(w, sheet_name="Özet", index=False)
        self.assertEqual(DataLoader.get_excel_sheet_names(p), ["Satışlar", "Özet"])
        res = DataLoader.load_file(p, sheet_name="Özet")
        self.assertEqual(list(res.df.columns), ["b"])
        with self.assertRaisesRegex(ValueError, "Excel sayfası bulunamadı"):
            DataLoader.load_file(p, sheet_name="Yanlış")

    def test_legacy_excel_uses_the_installed_xlrd_engine(self) -> None:
        with patch("core.data_loader.pd.ExcelFile") as reader:
            reader.return_value.__enter__.return_value.sheet_names = ["Veri"]
            self.assertEqual(DataLoader.get_excel_sheet_names("legacy.xls"), ["Veri"])
            reader.assert_called_once_with("legacy.xls", engine="xlrd")
        code = generate_python_code([], {"file_path": "legacy.xls", "file_type": "excel"})
        self.assertIn("engine='xlrd'", code)

    def test_legacy_excel_reads_literal_codes_and_generated_script_replays_them(self) -> None:
        # Minimal BIFF4 worksheet with a text identifier and a numeric cell.
        def record(kind, payload=b""):
            return struct.pack("<HH", kind, len(payload)) + payload

        def label(row, column, text):
            value = text.encode("ascii")
            return record(0x0204, struct.pack("<HHHH", row, column, 0, len(value)) + value)

        workbook = (
            record(0x0409, struct.pack("<HHH", 0x0400, 0x0010, 0))
            + record(0x0042, struct.pack("<H", 1252))
            + label(0, 0, "Code")
            + label(0, 1, "Value")
            + label(1, 0, "00123")
            + record(0x0203, struct.pack("<HHHd", 1, 1, 0, 12.5))
            + record(0x000A)
        )
        path = Path(self.path("legacy.xls"))
        path.write_bytes(workbook)
        loaded = DataLoader.load_file(str(path), options=ImportOptions(column_types={"Code": "text"}))
        self.assertEqual(loaded.df.to_dict("list"), {"Code": ["00123"], "Value": [12.5]})
        namespace = {}
        exec(generate_python_code([], loaded), namespace)
        pd.testing.assert_frame_equal(namespace["load_data"](str(path)), loaded.df)


class AnalyzerTests(unittest.TestCase):
    def test_profile_flags_skew_and_outliers(self) -> None:
        rep = DataAnalyzer.analyze(make_messy_frame())
        maas = rep.get_column_profile("Maaş")
        self.assertTrue(maas.is_skewed)
        self.assertGreaterEqual(maas.outliers_iqr, 2)
        self.assertEqual(rep.summary.duplicate_rows, 3)

    def test_edge_frames_do_not_crash(self) -> None:
        for df in (
            pd.DataFrame({"a": []}),
            pd.DataFrame({"a": [1.0]}),
            pd.DataFrame({"a": [np.nan] * 4, "b": ["x"] * 4}),
            pd.DataFrame({"f": [True, False], "d": pd.to_datetime(["2020-01-01", None])}),
        ):
            DataAnalyzer.analyze(df)

    def test_identifier_detection(self) -> None:
        self.assertTrue(is_identifier_like(pd.Series(range(10))))
        self.assertFalse(is_identifier_like(pd.Series([1, 1, 2, 3])))
        self.assertFalse(is_identifier_like(pd.Series([1.0, 2.0, 3.0])))

    def test_analysis_comments_use_observed_values_and_exclude_self_correlation(self) -> None:
        frame = pd.DataFrame({
            "Tutar": [3, 3, 4, 5, 100, None],
            "Bölge": ["<Ege>", "<Ege>", "<Ege>", "Doğu", "Kuzey", None],
            "Durum": ["Açık", "Açık", "Açık", "Açık", "Açık", None],
        })
        report = DataAnalyzer.analyze(frame)
        self.assertIn("“Tutar” sütununda", report.interpret())
        self.assertIn("1 satır", report.interpret())
        self.assertIn("sağa çarpık", report.columns[0].interpret(len(frame)))
        self.assertIn("“<Ege>”", report.columns[1].interpret(len(frame)))
        self.assertIn("%60,0", report.columns[1].interpret(len(frame)))
        self.assertIn("eksik", report.columns[2].interpret(len(frame)))
        self.assertNotIn("Kaldırılabilir", report.columns[2].recommendation)
        self.assertIn("“&lt;Ege&gt;”", DataAnalyzer.generate_html_report(report, "Örnek"))

        labels = ["Gelir", "Gider", "Süre"]
        corr = pd.DataFrame([[1, .2, -.95], [.2, 1, np.nan], [-.95, np.nan, 1]], index=labels, columns=labels)
        self.assertIn("“Gelir” ile “Süre”", interpret_correlation(corr))
        self.assertIn("(-0,95)", interpret_correlation(corr))
        self.assertIn("geçerli veri", interpret_correlation(pd.DataFrame()))

    def test_dates_and_frequencies_use_parsed_values_without_rewriting_input(self) -> None:
        values = ["2025-03-14", "2025/03/14", "14.03.2025", "2025-03-15",
                  "2025/03/15", "15.03.2025", "2025-03-16", "geçersiz", None]
        source = pd.DataFrame({"Tarih": values})
        report = DataAnalyzer.analyze(source)
        column = report.columns[0]
        self.assertEqual(column.inferred_type, "Tarih")
        self.assertEqual((column.unique_count, column.missing_count, column.invalid_dates), (3, 1, 1))
        self.assertEqual(dict(column.top_counts), {"2025-03-14": 3, "2025-03-15": 3, "2025-03-16": 1})
        self.assertIn("3 farklı tarih", column.interpret(len(source)))
        self.assertIn("1 dolu değer tarihe çevrilemedi", column.interpret(len(source)))
        self.assertEqual(source["Tarih"].iloc[:7].tolist(), values[:7])

        timezones = pd.DataFrame({"Saat": ["2026-01-02T09:00:00+03:00", "2026-01-02T08:00:00+02:00",
                                           "2026-01-02T12:00:00+02:00"]})
        profile = DataAnalyzer.analyze(timezones).columns[0]
        self.assertEqual((profile.inferred_type, profile.unique_count, profile.top_freq), ("Tarih", 2, 2))

    def test_comment_and_report_keep_nearby_quartiles_distinguishable(self) -> None:
        values = [1.0001, 1.0002, 1.0003, 1.0004, 1.0005, 1.0006, 1.0007]
        report = DataAnalyzer.analyze(pd.DataFrame({"Ölçüm": values}))
        comment = report.columns[0].interpret(len(values))
        self.assertIn("Medyan 1,0004", comment)
        self.assertIn("1,00025 ile 1,00055", comment)
        self.assertIn("<td>1,0004</td>", DataAnalyzer.generate_html_report(report, "Ölçümler"))

        almost_equal = [1 + index * 1e-13 for index in range(7)]
        profile = DataAnalyzer.analyze(pd.DataFrame({"Ölçüm": almost_equal})).columns[0]
        self.assertNotIn("1 ile 1 arasında", profile.interpret(len(almost_equal)))


class CleanerTests(unittest.TestCase):
    def test_every_action_through_apply_step(self) -> None:
        df = make_messy_frame()
        specs = [
            {"action": "drop_duplicates"},
            {"action": "strip_whitespace"},
            {"action": "drop_empty_or_constant", "params": {"drop_empty": True, "drop_constant": True}},
            {"action": "impute_stat", "columns": ["Yaş"], "params": {"strategy": "mean"}},
            {"action": "impute_stat", "columns": ["Puan"], "params": {"strategy": "median"}},
            {"action": "impute_stat", "columns": ["Şehir"], "params": {"strategy": "mode"}},
            {"action": "impute_knn", "columns": ["Maaş"], "params": {"n_neighbors": 5, "scale": True}},
            {"action": "handle_outliers", "columns": ["Maaş"], "params": {"method": "zscore", "strategy": "clip"}},
            {"action": "drop_missing", "columns": []},
        ]
        for spec in specs:
            df, meta = DataCleaner.apply_step(df, spec)
            self.assertIn("summary", meta, spec)
        self.assertEqual(int(df.isna().sum().sum()), 0)
        self.assertNotIn("Ülke", df.columns)

    def test_undo_and_reset_restore_exact_frames(self) -> None:
        raw = make_messy_frame()
        pm = PipelineManager()
        pm.load_dataset(raw)
        pm.run_drop_duplicates()
        after_dup = pm.current_df.copy()
        pm.run_impute_missing("median", columns=["Puan"])
        pm.run_handle_outliers("iqr", "clip", columns=["Maaş"])
        self.assertEqual(pm.step_count, 3)
        pm.undo()
        pm.undo()
        pd.testing.assert_frame_equal(pm.current_df, after_dup)
        pm.run_impute_missing("median", columns=["Puan"])
        pm.reset()
        pd.testing.assert_frame_equal(pm.current_df, raw)
        self.assertEqual(pm.step_count, 0)

    def test_knn_ignores_identifier_column(self) -> None:
        rng = np.random.default_rng(1)
        base = pd.DataFrame({"v": rng.normal(size=80), "w": rng.normal(size=80)})
        base.loc[[4, 9], "v"] = np.nan
        a = base.copy()
        a["Kimlik"] = np.arange(80)
        b = base.copy()
        b["Kimlik"] = np.arange(80)[::-1] * 1000  # wildly different ID scale
        spec = {"action": "impute_knn", "params": {"n_neighbors": 5, "scale": True}}
        out_a, _ = DataCleaner.apply_step(a, spec)
        out_b, _ = DataCleaner.apply_step(b, spec)
        np.testing.assert_allclose(out_a["v"], out_b["v"])

    def test_unchanged_step_is_not_recorded(self) -> None:
        pm = PipelineManager()
        pm.load_dataset(pd.DataFrame({"a": [1, 2, 3]}))
        step, meta = pm.run_drop_duplicates()
        self.assertIsNone(step)
        self.assertFalse(meta["changed"])


class CodeGenAndRecipeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _run_pipeline(self, csv_path: str):
        load = DataLoader.load_file(csv_path)
        pm = PipelineManager()
        pm.load_dataset(load.df)
        pm.run_drop_duplicates()
        pm.run_trim_whitespace()
        pm.run_drop_empty_or_constant()
        pm.run_impute_missing("median", columns=["Yaş", "Puan"])
        pm.run_impute_missing("mode", columns=["Şehir"])
        pm.run_impute_missing("knn", columns=["Maaş"], knn_neighbors=5)
        pm.run_handle_outliers("iqr", "clip", columns=["Maaş"])
        pm.run_handle_outliers("zscore", "median", columns=["Yaş"])
        return load, pm

    def test_generated_script_matches_application_result(self) -> None:
        src = os.path.join(self.tmp.name, "veri.csv")
        # Turkish Excel style: ';' delimiter, decimal comma, utf-8-sig, row-ID column
        make_messy_frame().to_csv(src, sep=";", decimal=",", index=False, encoding="utf-8-sig")
        load, pm = self._run_pipeline(src)
        self.assertIn("Maaş", load.decimal_comma_columns)

        code = generate_python_code(pm.steps, load)
        compile(code, "generated", "exec")
        script = os.path.join(self.tmp.name, "pipeline.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(code)
        proc = subprocess.run(
            [sys.executable, script],
            capture_output=True,
            encoding="cp1252",
            env={**os.environ, "PYTHONIOENCODING": "cp1252"},
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        out_csv = os.path.join(self.tmp.name, "veri_temiz.csv")
        with open(out_csv, "rb") as f:
            self.assertEqual(f.read(3), b"\xef\xbb\xbf")
        script_df = pd.read_csv(out_csv, encoding="utf-8-sig")
        ref = os.path.join(self.tmp.name, "ref.csv")
        pm.current_df.to_csv(ref, index=False, encoding="utf-8-sig")
        pd.testing.assert_frame_equal(script_df, pd.read_csv(ref, encoding="utf-8-sig"), rtol=1e-9)

    def test_generated_script_imports_only_what_it_uses(self) -> None:
        steps = [{"action": "drop_duplicates", "columns": [], "params": {}, "summary": ""}]
        code = generate_python_code(steps, None)
        self.assertNotIn("sklearn", code)
        self.assertNotIn("import numpy", code)
        knn = [{"action": "impute_knn", "columns": [], "params": {"n_neighbors": 3, "scale": False}}]
        code = generate_python_code(knn, None)
        self.assertIn("KNNImputer", code)
        self.assertNotIn("StandardScaler", code)

    def test_generated_script_matches_normalized_column_names(self) -> None:
        src = os.path.join(self.tmp.name, "header.csv")
        with open(src, "w", encoding="utf-8") as f:
            f.write("ad; ad;ad_1\n1;2,5;3\n")
        load = DataLoader.load_file(src)
        self.assertEqual(list(load.df.columns), ["ad", "ad_2", "ad_1"])
        namespace = {}
        exec(generate_python_code([], load), namespace)
        pd.testing.assert_frame_equal(namespace["load_data"](src), load.df)

    def test_generated_script_preserves_numeric_excel_headers(self) -> None:
        src = os.path.join(self.tmp.name, "numeric-header.xlsx")
        pd.DataFrame({250: [" text "]}).to_excel(src, engine="openpyxl", index=False)
        load = DataLoader.load_file(src)
        pm = PipelineManager()
        pm.load_dataset(load.df)
        pm.run_trim_whitespace(columns=["250"])
        namespace = {}
        exec(generate_python_code(pm.steps, load), namespace)
        pd.testing.assert_frame_equal(namespace["clean_data"](namespace["load_data"](src)), pm.current_df)

    def test_import_types_preserve_identifiers_and_replay_in_script(self) -> None:
        src = Path(self.tmp.name, "typed.csv")
        src.write_text(" kod |tutar|gün\n00123|1.234,50|10/12/2026\n00234|3.50|2026-02-01\n", encoding="utf8")
        options = ImportOptions(
            encoding="utf-8", delimiter="|", column_types={"kod": "text", "tutar": "number", "gün": "date"}
        )
        load = DataLoader.load_file(str(src), options=options)
        self.assertEqual(list(load.df["kod"]), ["00123", "00234"])
        self.assertEqual(list(load.df["tutar"]), [1234.5, 3.5])
        self.assertEqual(load.df["gün"].iloc[0], pd.Timestamp("2026-12-10"))
        self.assertEqual(load.df["gün"].iloc[1], pd.Timestamp("2026-02-01"))
        preview = DataLoader.load_file(str(src), options=options, nrows=1)
        pd.testing.assert_frame_equal(preview.df, load.df.head(1))
        namespace = {}
        exec(generate_python_code([], load), namespace)
        pd.testing.assert_frame_equal(namespace["load_data"](str(src)), load.df)

    def test_text_import_preserves_literal_missing_markers_in_csv_and_excel(self) -> None:
        from openpyxl import Workbook

        rows = [
            (" Kod ", "Otomatik Kod", "Tutar"),
            ("00017", "NA", "25"),
            ("NA", "NULL", "N/A"),
            ("NULL", "#N/A", "50"),
            ("N/A", "None", "75"),
            ("#N/A", "ok", "100"),
            ("", "", "125"),
        ]
        csv = Path(self.tmp.name, "codes.csv")
        csv.write_text("\n".join(",".join(row) for row in rows) + "\n", encoding="utf-8")
        xlsx = csv.with_suffix(".xlsx")
        workbook = Workbook()
        for row in rows:
            workbook.active.append(row)
        workbook.active["A6"].data_type = "s"
        workbook.active["B4"].data_type = "s"
        workbook.save(xlsx)
        workbook.close()

        options = ImportOptions(column_types={"Kod": "text", "Tutar": "number"})
        for path in (csv, xlsx):
            with self.subTest(path=path.suffix):
                load = DataLoader.load_file(str(path), options=options)
                self.assertEqual(load.df["Kod"].dropna().tolist(), ["00017", "NA", "NULL", "N/A", "#N/A"])
                self.assertTrue(pd.isna(load.df["Kod"].iloc[-1]))
                self.assertEqual(load.df["Otomatik Kod"].dropna().tolist(), ["ok"])
                self.assertEqual(load.df["Tutar"].dropna().tolist(), [25, 50, 75, 100, 125])
                self.assertTrue(pd.isna(load.df["Tutar"].iloc[1]))
                preview = DataLoader.load_file(str(path), options=options, nrows=3)
                pd.testing.assert_frame_equal(preview.df[["Kod", "Tutar"]], load.df[["Kod", "Tutar"]].head(3))
                self.assertTrue(preview.df["Otomatik Kod"].isna().all())
                namespace = {}
                exec(generate_python_code([], load), namespace)
                pd.testing.assert_frame_equal(namespace["load_data"](str(path)), load.df)

    def test_constant_column_rule_preserves_missing_values_in_recipes_and_scripts(self) -> None:
        source = pd.DataFrame({
            "seyrek": [100.0, None, None],
            "eksik": [5.0, 5.0, None],
            "dolu_sabit": [7, 7, 7],
            "bos": [None, None, None],
        })
        recipe = {
            "version": 1,
            "steps": [
                {"action": "drop_empty_or_constant"},
                {"action": "impute_stat", "columns": ["seyrek"], "params": {"strategy": "median"}},
            ],
        }
        validation = validate_recipe(source, recipe)
        result = execute_validated_recipe(source, validation)
        self.assertEqual(result.final_df.columns.tolist(), ["seyrek", "eksik"])
        self.assertEqual(result.final_df["seyrek"].tolist(), [100.0, 100.0, 100.0])
        self.assertTrue(pd.isna(result.final_df["eksik"].iloc[-1]))
        namespace = {}
        exec(generate_python_code(recipe["steps"]), namespace)
        pd.testing.assert_frame_equal(namespace["clean_data"](source), result.final_df)

    def test_knn_manual_features_survive_recipe_and_script(self) -> None:
        df = pd.DataFrame({"id": [1, 2, 3], "ölçüm": [0., 100., np.nan]})
        pm = PipelineManager()
        pm.load_dataset(df)
        pm.run_impute_missing("knn", ["ölçüm"], knn_neighbors=1, scale=False)
        self.assertAlmostEqual(pm.current_df["ölçüm"].iloc[2], 50.)
        pm.reset()
        pm.run_impute_missing("knn", ["ölçüm"], knn_neighbors=1, scale=False, feature_columns=["id"])
        self.assertAlmostEqual(pm.current_df["ölçüm"].iloc[2], 100.)
        result = execute_validated_recipe(df, validate_recipe(df, {"steps": pm.export_step_dicts()}))
        pd.testing.assert_frame_equal(result.final_df, pm.current_df)
        namespace = {}
        exec(generate_python_code(pm.steps), namespace)
        pd.testing.assert_frame_equal(namespace["clean_data"](df), pm.current_df)

    def test_global_steps_apply_to_columns_on_new_data(self) -> None:
        df = pd.DataFrame({"a": [1.0, None, 3.0], "b": [10.0, 20.0, 30.0]})
        pm = PipelineManager()
        pm.load_dataset(df)
        pm.run_impute_missing("median")
        self.assertEqual(pm.steps[0].columns, [])

        other = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [10.0, None, 30.0]})
        recipe = {"steps": pm.export_step_dicts()}
        result = execute_validated_recipe(other, validate_recipe(other, recipe))
        self.assertEqual(result.final_df["b"].iloc[1], 20.0)

        pm.reset()
        pm.run_impute_missing("knn", knn_neighbors=5)
        self.assertEqual(pm.steps[0].params["n_neighbors"], 5)

    def test_invalid_recipe_steps_do_not_block_valid_steps(self) -> None:
        df = pd.DataFrame({"a": [5, 5], "b": [" x ", "y"]})
        recipe = {
            "steps": [
                None,
                {"action": "impute_knn", "params": {"n_neighbors": "bad"}},
                {"action": "strip_whitespace", "columns": "b"},
                {"action": "drop_empty_or_constant"},
                {"action": "handle_outliers"},
                {"action": "strip_whitespace", "columns": ["b"]},
            ]
        }
        result = execute_validated_recipe(df, validate_recipe(df, recipe))
        self.assertEqual((result.applied_count, result.skipped_count), (2, 4))
        self.assertEqual(result.final_df.to_dict("list"), {"b": ["x", "y"]})

    def test_recipe_roundtrip_and_faulty_recipe(self) -> None:
        src = os.path.join(self.tmp.name, "r.csv")
        make_messy_frame().to_csv(src, index=False, encoding="utf-8-sig")
        load, pm = self._run_pipeline(src)
        expected = pm.current_df.copy()

        recipe_path = os.path.join(self.tmp.name, "r.json")
        save_recipe(recipe_path, pm.raw_df, pm.steps)
        with open(recipe_path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(len(data["steps"]), pm.step_count)

        pm.reset()
        val = validate_recipe(pm.current_df, load_recipe(recipe_path))
        self.assertTrue(val.is_fully_valid)
        result = execute_validated_recipe(pm.current_df, val)
        pd.testing.assert_frame_equal(result.final_df, expected)

        faulty = {
            "steps": [
                {"action": "impute_stat", "columns": ["Yaş", "YOK", "Şehir"], "params": {"strategy": "median"}},
                {"action": "impute_knn", "columns": ["HAYALET"], "params": {"n_neighbors": 5}},
                {"action": "bilinmeyen_islem", "columns": [], "params": {}},
            ]
        }
        val = validate_recipe(load.df, faulty)
        self.assertEqual((val.applicable_steps, val.partial_steps, val.skipped_steps), (1, 1, 2))
        res = execute_validated_recipe(load.df, val)
        self.assertEqual(res.applied_count, 1)
        self.assertEqual(res.skipped_count, 2)


class BackgroundJobTests(unittest.TestCase):
    def test_search_is_turkish_aware_and_cancelled_at_checkpoint(self) -> None:
        df = pd.DataFrame({"Şehir": ["İZMİR", "IĞDIR", None], "Kod": ["001", "002", "003"]})
        self.assertEqual(matching_rows(df, "izmir").tolist(), [0])
        self.assertEqual(matching_rows(df, "ığdır").tolist(), [1])
        self.assertEqual(matching_rows(df, "001").tolist(), [0])
        with self.assertRaises(OperationCancelled):
            matching_rows(df, "001", self.cancel)

    def test_correlation_blocks_preserve_pairwise_missing_semantics(self) -> None:
        rng = np.random.default_rng(9)
        values = rng.integers(0, 30, size=(100, 34)).astype(float)
        values[rng.random(values.shape) < .12] = np.nan
        df = pd.DataFrame(values, columns=[f"c{i}" for i in range(34)])
        for method in ("pearson", "spearman"):
            expected = DataAnalyzer.compute_correlation(df, method=method)
            actual = DataAnalyzer.compute_correlation(df, method=method, checkpoint=lambda: None)
            pd.testing.assert_frame_equal(actual, expected)
        with self.assertRaises(OperationCancelled):
            DataAnalyzer.compute_correlation(df, checkpoint=self.cancel)

    def test_cancelled_export_preserves_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "output.xlsx")
            path.write_bytes(b"previous file")
            df = pd.DataFrame({"v": [1, 2, 3]})
            with self.assertRaises(OperationCancelled):
                write_atomic(str(path), lambda target: write_xlsx(df, target, self.cancel, lambda _: None),
                             lambda: None)
            self.assertEqual(path.read_bytes(), b"previous file")
            self.assertEqual(list(Path(root).iterdir()), [path])

    def test_streamed_exports_preserve_excel_text_and_csv_bom(self) -> None:
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as root:
            xlsx = Path(root, "text.xlsx")
            csv = Path(root, "text.csv")
            frame = pd.DataFrame({"=Başlık": ["=2+2", "#N/A"], "Sayı": [2.5, np.nan]})
            write_xlsx(frame, xlsx, lambda: None, lambda _: None)
            with xlsx.open("rb") as file:
                workbook = load_workbook(file, read_only=True)
                rows = list(workbook.active.iter_rows())
                self.assertEqual([row[0].value for row in rows], ["=Başlık", "=2+2", "#N/A"])
                self.assertTrue(all(row[0].data_type == "s" for row in rows))
                workbook.close()
            write_csv(frame, csv, lambda: None, lambda _: None)
            self.assertTrue(csv.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertEqual(pd.read_csv(csv, keep_default_na=False).iloc[1, 0], "#N/A")

    def test_excel_export_writes_long_integers_as_exact_text(self) -> None:
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as root:
            xlsx = Path(root, "identifiers.xlsx")
            values = [999_999_999_999_999, 1_000_000_000_000_001, 9_007_199_254_740_993, -(2**63), None]
            frame = pd.DataFrame({
                "id": pd.array(values, dtype="Int64"),
                "unsigned": pd.array([2**64 - 1, 5, 6, 7, 8], dtype="UInt64"),
                "tutar": [2.5, 3.5, 1.0, 9.0, 4.0],
            })
            write_xlsx(frame, xlsx, lambda: None, lambda _: None)
            workbook = load_workbook(xlsx, read_only=True)
            try:
                cells = list(workbook.active.iter_rows())[1:]
                self.assertEqual([row[0].value for row in cells],
                                 [values[0], *map(str, values[1:4]), None])
                self.assertEqual([row[0].data_type for row in cells[:4]], ["n", "s", "s", "s"])
                self.assertEqual(cells[0][1].value, "18446744073709551615")
                self.assertEqual(cells[0][1].data_type, "s")
                self.assertEqual(cells[0][2].value, 2.5)
                self.assertEqual(cells[0][2].data_type, "n")
            finally:
                workbook.close()

    @staticmethod
    def cancel():
        raise OperationCancelled


if __name__ == "__main__":
    unittest.main(verbosity=2)
