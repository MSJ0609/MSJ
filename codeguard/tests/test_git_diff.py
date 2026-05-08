"""Tests for the git diff scanner."""

import pytest

from codeguard.scanners.git_diff import (
    DiffChunk,
    chunk_for_review,
    parse_diff_text,
)


class TestParseDiffText:
    """Tests for parse_diff_text()."""

    def test_basic_parsing(self, sample_diff_text):
        chunks = parse_diff_text(sample_diff_text)
        assert len(chunks) >= 2  # auth.py, utils.py, maybe config.py

        files = {c.file for c in chunks}
        assert "src/auth.py" in files
        assert "src/utils.py" in files

    def test_language_inference(self):
        diff = """diff --git a/src/main.py b/src/main.py
--- a/src/main.py
+++ b/src/main.py
@@ -1,3 +1,4 @@
+def hello():
+    return "world"
"""
        chunks = parse_diff_text(diff)
        assert len(chunks) == 1
        assert chunks[0].language == "python"

    def test_js_language_inference(self):
        diff = """diff --git a/src/app.js b/src/app.js
--- a/src/app.js
+++ b/src/app.js
@@ -1,2 +1,3 @@
+const x = 1;
"""
        chunks = parse_diff_text(diff)
        assert chunks[0].language == "javascript"

    def test_added_lines(self):
        diff = """diff --git a/test.py b/test.py
--- a/test.py
+++ b/test.py
@@ -5,6 +5,7 @@
+line_added_1
+line_added_2
"""
        chunks = parse_diff_text(diff)
        assert len(chunks) == 1
        assert len(chunks[0].lines_added) == 2
        assert chunks[0].lines_added[0][1] == "line_added_1"

    def test_deleted_lines(self):
        diff = """diff --git a/test.py b/test.py
--- a/test.py
+++ b/test.py
@@ -5,6 +5,5 @@
-line_deleted_1
-line_deleted_2
"""
        chunks = parse_diff_text(diff)
        assert len(chunks) == 1
        assert len(chunks[0].lines_deleted) == 2
        assert chunks[0].lines_deleted[0][1] == "line_deleted_1"

    def test_empty_diff(self):
        chunks = parse_diff_text("")
        assert chunks == []

    def test_no_change_diff(self):
        diff = """diff --git a/empty.py b/empty.py
--- a/empty.py
+++ b/empty.py
"""
        chunks = parse_diff_text(diff)
        # No actual changes — should be empty or filtered
        assert all(c.is_empty for c in chunks) or len(chunks) == 0

    def test_multiple_files(self, sample_diff_text):
        chunks = parse_diff_text(sample_diff_text)
        assert len(chunks) >= 2


class TestChunkForReview:
    """Tests for chunk_for_review()."""

    def test_empty_input(self):
        result = chunk_for_review([])
        assert result == []

    def test_single_small_chunk(self):
        chunk = DiffChunk(file="a.py", lines_added=[(1, "x = 1")], language="python")
        result = chunk_for_review([chunk], max_lines=500)
        assert len(result) == 1
        assert len(result[0]) == 1

    def test_batching_small_files(self):
        chunks = [
            DiffChunk(file=f"file_{i}.py", lines_added=[(1, "x") for _ in range(10)])
            for i in range(20)
        ]
        result = chunk_for_review(chunks, max_lines=500)
        # 20 files * 10 lines = 200 lines total → fits in 1 group
        assert len(result) == 1
        assert len(result[0]) == 20

    def test_large_file_gets_own_group(self):
        small = DiffChunk(file="small.py", lines_added=[(1, "x")])
        large = DiffChunk(
            file="large.py",
            lines_added=[(i, f"line_{i}") for i in range(1000)],
        )
        result = chunk_for_review([small, large], max_lines=500)
        assert len(result) == 2  # large gets own group, small too
        # Find the group with large.py
        large_group = [g for g in result if any(c.file == "large.py" for c in g)]
        assert len(large_group) == 1
        assert len(large_group[0]) == 1

    def test_split_on_max_lines(self):
        chunks = [
            DiffChunk(file=f"f{i}.py", lines_added=[(j, "x") for j in range(200)])
            for i in range(5)
        ]
        # 5 * 200 = 1000 → needs 2 groups with max_lines=500
        result = chunk_for_review(chunks, max_lines=500)
        assert len(result) >= 2


class TestDiffChunk:
    """Tests for DiffChunk itself."""

    def test_to_text(self):
        chunk = DiffChunk(
            file="test.py",
            lines_added=[(1, "x = 1"), (2, "y = 2")],
            language="python",
        )
        text = chunk.to_text()
        assert "File: test.py" in text
        assert "x = 1" in text
        assert "```python" in text

    def test_line_count(self):
        chunk = DiffChunk(
            file="test.py",
            lines_added=[(1, "a"), (2, "b"), (3, "c")],
            lines_deleted=[(1, "x")],
        )
        assert chunk.line_count == 3  # max(3, 1)

    def test_is_empty(self):
        chunk = DiffChunk(file="test.py")
        assert chunk.is_empty
