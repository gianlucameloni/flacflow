import unittest
from unittest.mock import patch

import edge_scope


class Scope(unittest.TestCase):
    @patch("edge_scope.baseline", return_value="verified")
    @patch("edge_scope.changed_paths")
    def test_compare_to_last_publication(self, paths, baseline):
        paths.return_value = ["README.md"]
        self.assertFalse(edge_scope.required("repo", "new"))
        paths.assert_called_once_with("verified", "new")
        paths.return_value.append("backend/flacflow/main.py")
        self.assertTrue(edge_scope.required("repo", "new"))
        paths.return_value = []
        self.assertTrue(edge_scope.required("repo", "new"))

    @patch("edge_scope.baseline", side_effect=OSError)
    def test_registry_unavailable(self, baseline):
        self.assertTrue(edge_scope.required("repo", "new"))
