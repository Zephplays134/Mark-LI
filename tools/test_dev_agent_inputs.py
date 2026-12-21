"""Focused checks for multi-input coding-agent references and project scans."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from actions import dev_agent


class UploadedProjectRootTests(unittest.TestCase):
    def test_infers_one_shared_source_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = [root / "app.py", root / "helpers.py"]
            for path in files:
                path.touch()
            inferred, problem = dev_agent._uploaded_project_root(
                [str(path) for path in files])
            self.assertEqual(inferred, root)
            self.assertEqual(problem, "")

    def test_infers_html_and_css_project_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            html = root / "index.html"
            css = root / "style.css"
            html.touch()
            css.touch()
            inferred, problem = dev_agent._uploaded_project_root(
                [str(html), str(css)])
            self.assertEqual(inferred, root)
            self.assertEqual(problem, "")

    def test_refuses_ambiguous_source_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            left, right = root / "left", root / "right"
            left.mkdir()
            right.mkdir()
            (left / "app.py").touch()
            (right / "helpers.py").touch()
            inferred, problem = dev_agent._uploaded_project_root(
                [str(left / "app.py"), str(right / "helpers.py")])
            self.assertIsNone(inferred)
            self.assertIn("shared project folder", problem)

    def test_rejects_multiple_project_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            left, right = root / "left", root / "right"
            left.mkdir()
            right.mkdir()
            inferred, problem = dev_agent._uploaded_project_root(
                [str(left), str(right)])
            self.assertIsNone(inferred)
            self.assertIn("one project folder", problem)


class ReferenceInputTests(unittest.TestCase):
    def test_loads_text_and_resized_image_but_skips_secrets(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            (project / "main.py").write_text("print('project')", encoding="utf-8")
            text = root / "notes.md"
            text.write_text("Use a dark blue palette.", encoding="utf-8")
            secret = root / "api_keys.json"
            secret.write_text('{"api_key":"do-not-send"}', encoding="utf-8")
            image = root / "mock.png"
            Image.new("RGB", (2400, 1200), "navy").save(image)

            context, parts = dev_agent._reference_inputs(
                [str(text), str(secret), str(image)], project_dir=project)

            self.assertIn("Use a dark blue palette.", context)
            self.assertNotIn("do-not-send", context)
            self.assertEqual(len(parts), 1)
            self.assertIn("mock.png", context)

    def test_selected_project_text_is_skipped_only_if_scan_included_it(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            selected = project / "large.md"
            selected.write_text("A" * (dev_agent._MAX_FILE_CHARS + 100),
                                encoding="utf-8")

            context, _ = dev_agent._reference_inputs(
                [str(selected)], project_dir=project, included_project_texts=set())
            self.assertIn("A" * 100, context)

            included, _ = dev_agent._reference_inputs(
                [str(selected)], project_dir=project,
                included_project_texts={"large.md"})
            self.assertEqual(included, "")

    def test_scan_is_ordered_and_does_not_read_protected_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i in range(20):
                (root / f"module_{i:02}.py").write_text(
                    f"VALUE = {i}\n", encoding="utf-8")
            secrets = root / "api_keys.json"
            secrets.write_text('{"api_key":"do-not-send"}', encoding="utf-8")

            tree, texts, _ = dev_agent._scan(root)

            self.assertEqual(tree, sorted(tree))
            self.assertNotIn("api_keys.json", texts)
            self.assertNotIn("do-not-send", "\n".join(texts.values()))
            self.assertEqual(texts["module_00.py"].strip(), "VALUE = 0")


class MultimodalPlanningTests(unittest.TestCase):
    def test_project_planner_receives_visual_parts(self):
        image_part = object()
        response = SimpleNamespace(text='{"project_name":"sample","files":[]}')
        model = SimpleNamespace(generate_content=lambda contents: (
            self.assertIsInstance(contents, list),
            self.assertIs(contents[1], image_part),
            response,
        )[-1])

        with patch.object(dev_agent, "_get_model", return_value=model):
            plan = dev_agent._plan_project("Build a UI", "python", [image_part])

        self.assertEqual(plan["project_name"], "sample")

    def test_improve_planner_receives_visual_parts(self):
        image_part = object()
        response = SimpleNamespace(text='{"summary":"Update the UI","changes":[]}')
        captured = []

        def generate(contents):
            captured.append(contents)
            return response

        model = SimpleNamespace(generate_content=generate)
        with patch.object(dev_agent, "_get_model", return_value=model):
            plan = dev_agent._plan_changes(
                Path("sample"), "Update the UI", "Project context", [image_part])

        self.assertEqual(plan["summary"], "Update the UI")
        self.assertIs(captured[0][1], image_part)

    def test_explicit_folder_and_build_ignore_root_inference(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            left, right = root / "left", root / "right"
            left.mkdir()
            right.mkdir()
            (left / "a.py").touch()
            (right / "b.py").touch()
            uploaded = [str(left / "a.py"), str(right / "b.py")]

            with patch.object(dev_agent, "_start_improve",
                              return_value="improving") as start_improve:
                self.assertEqual(dev_agent.dev_agent({
                    "mode": "improve", "folder": str(root),
                    "description": "change it", "_uploaded_files": uploaded,
                }), "improving")
                start_improve.assert_called_once()

            with patch.object(dev_agent, "_start_build",
                              return_value="building") as start_build:
                self.assertEqual(dev_agent.dev_agent({
                    "mode": "build", "description": "build something",
                    "_uploaded_files": uploaded,
                }), "building")
                start_build.assert_called_once()


class FileDropZoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        from gui.widgets import FileDropZone

        cls.app = QApplication.instance() or QApplication([])
        cls.drop_zone_type = FileDropZone

    def test_selects_multiple_files_with_one_project_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            source = root / "reference.py"
            source.touch()
            image = root / "mock.png"
            image.touch()

            drop_zone = self.drop_zone_type()
            drop_zone._add_files([str(project), str(source), str(image)],
                                 append=False)
            self.assertEqual(drop_zone.current_file(), str(project))
            self.assertEqual(len(drop_zone.current_files()), 3)
            drop_zone.clear_file()
            self.assertEqual(drop_zone.current_files(), [])
            drop_zone.close()


if __name__ == "__main__":
    unittest.main()
