#!/usr/bin/env python
"""
Smoke and unit tests for osmium-scrape.py and utils.py.

Downloads Andorra's Geofabrik PBF into a temporary directory, runs the CLI
against recipes in filters.toml, verifies the resulting GeoPackages, and
cleans up all temporary files on exit.
"""
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

import geopandas as gpd

import osmium

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "osmium_scrape.py"
TEST_PBF_URL = "https://download.geofabrik.de/europe/andorra/andorra-latest.osm.pbf"

sys.path.insert(0, str(HERE))
from utils import _build_prefilter, _compile_matcher, match_categories  # noqa: E402


class _FakeTag:
    def __init__(self, k, v):
        self.k, self.v = k, v


class _FakeTagList(dict):
    def __iter__(self):
        return (_FakeTag(k, v) for k, v in self.items())


class TestMatchCategories(unittest.TestCase):
    def test_single_wildcard_and_multi_key_matchers(self):
        categories = {
            "retail": [{"shop": "*"}],
            "bus_stop": [{"public_transport": "platform", "bus": "yes"}],
            "cafe": [{"amenity": "cafe"}],
        }
        self.assertEqual(match_categories({"shop": "bakery"}, categories), ["retail"])
        self.assertEqual(
            match_categories({"public_transport": "platform", "bus": "yes"}, categories),
            ["bus_stop"],
        )
        self.assertEqual(match_categories({"public_transport": "platform"}, categories), [])
        self.assertEqual(
            match_categories({"shop": "books", "amenity": "cafe"}, categories),
            ["retail", "cafe"],
        )

    def test_compiled_matcher_and_prefilter(self):
        categories = {
            "retail": [{"shop": "*"}],
            "bus_stop": [{"public_transport": "platform", "bus": "yes"}],
            "cafe": [{"amenity": "cafe"}],
        }
        match = _compile_matcher(categories)
        self.assertEqual(
            match(_FakeTagList({"amenity": "cafe", "shop": "books"})),
            ["retail", "cafe"],  # preserves category definition order
        )
        self.assertEqual(
            match(_FakeTagList({"public_transport": "platform", "bus": "yes"})),
            ["bus_stop"],
        )
        self.assertEqual(match(_FakeTagList({"public_transport": "platform"})), [])

        self.assertIsInstance(_build_prefilter(categories), osmium.filter.KeyFilter)
        self.assertIsInstance(
            _build_prefilter({"cafe": [{"amenity": "cafe"}]}),
            osmium.filter.TagFilter,
        )
        self.assertIsInstance(_build_prefilter({}), osmium.filter.EmptyTagFilter)


class TestOsmiumScrapeSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="osmium_smoke_")
        cls.addClassCleanup(cls._tmpdir.cleanup)
        cls.tmp_path = Path(cls._tmpdir.name)
        cls.pbf_path = cls.tmp_path / "andorra-latest.osm.pbf"
        urllib.request.urlretrieve(TEST_PBF_URL, cls.pbf_path)

    def _run_cli(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd or self.tmp_path,
            capture_output=True,
            text=True,
        )

    def test_pois_recipe_writes_valid_gpkg(self):
        result = self._run_cli(str(self.pbf_path), "pois")
        self.assertEqual(result.returncode, 0, msg=result.stderr)

        out_gpkg = self.tmp_path / "andorra-latest_pois.gpkg"
        self.assertTrue(out_gpkg.is_file())

        gdf = gpd.read_file(out_gpkg, layer="pois")
        self.assertGreater(len(gdf), 0)
        self.assertEqual(list(gdf.columns), ["id", "type", "categories", "geometry"])
        self.assertEqual(gdf.crs.to_epsg(), 4326)
        self.assertTrue(gdf.geometry.notna().all())
        self.assertTrue(gdf["categories"].str.len().gt(0).all())

    def test_pt_routes_assembles_relation_geometries(self):
        out_gpkg = self.tmp_path / "routes.gpkg"
        result = self._run_cli(str(self.pbf_path), "pt-routes", "-o", str(out_gpkg))
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertTrue(out_gpkg.is_file())

        gdf = gpd.read_file(out_gpkg, layer="pt-routes")
        self.assertGreater(len(gdf), 0)
        self.assertTrue((gdf["type"] == "r").any())
        self.assertTrue(
            set(gdf.geometry.geom_type).issubset({"LineString", "MultiLineString"})
        )

    def test_unknown_recipe_fails_cleanly(self):
        result = self._run_cli(str(self.pbf_path), "does-not-exist")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown recipe", result.stderr)


if __name__ == "__main__":
    unittest.main()
