#!/usr/bin/env python
"""
Extract features from an OSM PBF file using a recipe from filters.toml
and write them to a single-layer GeoPackage (EPSG:4326).

Usage:
    osmium-scrape.py <pbf> <recipe> [-o OUTPUT] [-f FILTERS]
"""
import argparse
import sys
import tomllib
from pathlib import Path

from utils import extract_features

DEFAULT_FILTERS = Path(__file__).resolve().parent / "filters.toml"


def pbf_stem(path: Path) -> str:
    """Strip .osm.pbf (or final suffix) to build a clean output stem."""
    name = path.name
    if name.endswith(".osm.pbf"):
        return name[: -len(".osm.pbf")]
    return path.stem


def load_recipe(filters_path: Path, recipe: str) -> dict:
    with filters_path.open("rb") as f:
        config = tomllib.load(f)
    if recipe not in config or not isinstance(config[recipe], dict):
        available = ", ".join(sorted(config.keys()))
        raise KeyError(f"Unknown recipe '{recipe}'. Available: {available}")
    return config[recipe]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pbf", type=Path, help="Path to input .osm.pbf file")
    parser.add_argument("recipe", help="Recipe name from filters.toml (e.g. pois, pt-routes)")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output GeoPackage path (default: <pbf_stem>_<recipe>.gpkg in current directory)",
    )
    parser.add_argument(
        "-f",
        "--filters",
        type=Path,
        default=DEFAULT_FILTERS,
        help="Path to filters TOML file (default: %(default)s)",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    if not args.pbf.is_file():
        print(f"Error: PBF file not found: {args.pbf}", file=sys.stderr)
        return 1
    if not args.filters.is_file():
        print(f"Error: filters file not found: {args.filters}", file=sys.stderr)
        return 1

    try:
        categories = load_recipe(args.filters, args.recipe)
    except (KeyError, tomllib.TOMLDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    gdf = extract_features(args.pbf, categories)
    gdf["categories"] = gdf["categories"].apply(lambda cats: ",".join(cats))

    output_path = args.output or Path.cwd() / f"{pbf_stem(args.pbf)}_{args.recipe}.gpkg"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(output_path, layer=args.recipe, driver="GPKG")

    print(f"Wrote {len(gdf)} features to {output_path} (layer: {args.recipe})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
