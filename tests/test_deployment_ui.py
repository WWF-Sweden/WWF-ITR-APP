"""Check deployment controls through the running Streamlit interface."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from db import database

ROOT = Path(__file__).resolve().parents[1]


class DeploymentUITests(unittest.TestCase):
    PRESCORED = "Pre-scored portfolio"  # must match PRESCORED_SOURCE in app.py

    def test_database_controls_and_upload_warnings_follow_mode(self):
        from utils import data_loader
        for mode in (None, "cloud", "local"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ), patch.object(database, "_DB_DIR", directory), patch.object(
                    data_loader, "download_sample_prescored_data",
                    side_effect=RuntimeError("offline in tests"),
                ):
                    os.environ.pop("ITR_DEPLOYMENT", None)
                    if mode is not None:
                        os.environ["ITR_DEPLOYMENT"] = mode
                    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
                    self.assertFalse(app.exception)
                    source = next(r for r in app.radio if r.label == "Data Source")
                    self.assertEqual("Load from Database" in source.options, mode == "local")
                    expected = "database enabled" if mode == "local" else "database disabled"
                    self.assertTrue(any(expected in c.value for c in app.caption))
                    for option in ("Upload Custom Data", self.PRESCORED):
                        source.set_value(option).run()
                        self.assertFalse(app.exception)  # also covers a failed sample download
                        if option == self.PRESCORED:
                            choice = next(r for r in app.radio if r.label == "Pre-scored file")
                            choice.set_value("Upload my own file").run()
                            self.assertFalse(app.exception)
                        warning = any("Dataset database disabled" in w.value for w in app.warning)
                        self.assertEqual(warning, mode != "local")
                    self.assertEqual(list(Path(directory).iterdir()), [])

    def test_prescored_sample_loads(self):
        import pandas as pd
        from utils import data_loader
        with tempfile.TemporaryDirectory() as db_dir, tempfile.TemporaryDirectory() as data_dir:
            path = Path(data_dir) / "sample.xlsx"
            rows = [
                {"company_id": cid, "company_name": f"Company {cid}", "investment_value": iv,
                 "scope": sc, "time_frame": tf, "temperature_score": ts,
                 "sector": sector, "region": "Europe"}
                for cid, iv, sector, ts in (("C1", 100.0, "Utilities", 2.1),
                                            ("C2", 300.0, "Industrials", 3.4))
                for tf in ("short", "mid", "long")
                for sc in ("S1", "S2", "S1S2", "S3", "S1S2S3")
            ]
            pd.DataFrame(rows).to_excel(path, index=False)
            with patch.dict(os.environ), patch.object(database, "_DB_DIR", db_dir), patch.object(
                data_loader, "download_sample_prescored_data", return_value=str(path),
            ):
                os.environ.pop("ITR_DEPLOYMENT", None)
                app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
                next(r for r in app.radio if r.label == "Data Source").set_value(self.PRESCORED).run()
                app.button(key="load_data_btn").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state["data_mode"], "provider_scores")
                self.assertEqual(app.session_state["provider_scores_df"]["company_id"].nunique(), 2)
                self.assertEqual(list(Path(db_dir).iterdir()), [])
                
    def test_sample_review_hides_saving_in_demo_and_allows_it_locally(self):
        from utils import data_loader
        for mode in (None, "local"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ), patch.object(database, "_DB_DIR", directory), patch.object(
                    data_loader, "download_sample_data", return_value=(
                        str(ROOT / "data/data_provider_example_360.xlsx"),
                        str(ROOT / "data/example_portfolio_360.csv"),
                    ),
                ):
                    os.environ.pop("ITR_DEPLOYMENT", None)
                    if mode:
                        os.environ["ITR_DEPLOYMENT"] = mode
                    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
                    app.button(key="load_data_btn").click().run()
                    self.assertFalse(app.exception)
                    self.assertTrue(app.session_state["data_loaded"])
                    save_buttons = [b for b in app.button if b.key == "save_to_db"]
                    self.assertEqual(len(save_buttons), 1 if mode else 0)
                    if mode:
                        save_buttons[0].click().run()
                        self.assertFalse(app.exception)
                        self.assertEqual(database.list_datasets()[0]["name"], "my_dataset")
                    else:
                        self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
