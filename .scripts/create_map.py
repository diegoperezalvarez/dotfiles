#!/usr/bin/env python
"""
Visualise a geospatial file in a browser using folium or keplergl.
"""
import os
import sys
import argparse
import platform
import subprocess
import webbrowser
from pathlib import Path

import geopandas as gpd
import pandas as pd
from keplergl import KeplerGl


def ensure_path_to_file(path: Path):
    path = path.resolve()
    if "microsoft" in platform.uname().release.lower():
        return subprocess.check_output(
            ["wslpath", "-w", str(path)],
            text=True
        ).strip()
    else:
        return path.as_uri()


def process_args():
    parser = argparse.ArgumentParser(
        description=__doc__
    )
    parser.add_argument(
        "input_file",
        type=Path,
        help="Input file readable by GeoPandas."
    )
    geom_group = parser.add_mutually_exclusive_group()
    geom_group.add_argument(
        "--geometry-column",
        default="geometry",
        metavar="COLUMN",
        help="Column containing WKT geometries (default: %(default)s)."
    )
    geom_group.add_argument(
        "--xy-columns",
        nargs=2,
        metavar=("X_COLUMN", "Y_COLUMN"),
        help="Columns containing X and Y coordinates."
    )
    parser.add_argument(
        "--map-type",
        nargs="?",
        default="folium",
        help="Mapping frontend, either 'folium' or 'kepler'"
    )
    parser.add_argument(
        "-c",
        "--crs",
        default="EPSG:4326",
        help="Coordinate reference system for WKT geometries (default: %(default)s)."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output HTML file. Defaults to <input-file>.html."
    )
    args = parser.parse_args()

    if args.output is None:
        args.output = args.input_file.with_suffix(".html")

    return args


def read_file(file_path):
    if Path(file_path).suffix == ".parquet":
        return pd.read_parquet(file_path)

    return gpd.read_file(file_path)


def make_folium_map(gdf: gpd.GeoDataFrame, output_path: Path) -> None:
    if len(gdf) > 50_000:
        print(f"Randomly sampling as {len(gdf)=}")
        gdf = gdf.sample(50_000)

    gdf.explore(
        tiles=(
            "https://server.arcgisonline.com/ArcGIS/rest/services/"
            "World_Imagery/MapServer/tile/{z}/{y}/{x}"
        ),
        attr=(
            "Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, "
            "AEX, GeoEye, Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the "
            "GIS User Community"
        )
    ).save(output_path)


def make_kepler_map(gdf: gpd.GeoDataFrame, output_path: Path) -> None:
    kepler_map = KeplerGl()
    kepler_map.add_data(data=gdf, name="data")
    kepler_map.save_to_html(file_name=str(output_path))


def main():
    args = process_args()

    input_file = args.input_file
    print(args.input_file)
    geom_col = args.geometry_column
    crs = args.crs
    output_html = str(args.output)

    gdf = read_file(input_file)

    if not isinstance(gdf, gpd.GeoDataFrame):
        if args.xy_columns:
            x_col, y_col = args.xy_columns
            gdf = gpd.GeoDataFrame(
                gdf,
                geometry=gpd.points_from_xy(
                    gdf[x_col],
                    gdf[y_col],
                ),
                crs=args.crs,
            )
        else:
            gdf = gpd.GeoDataFrame(
                gdf.drop(columns=[args.geometry_column]),
                geometry=gpd.GeoSeries.from_wkt(
                    gdf[args.geometry_column]
                ),
                crs=args.crs,
            )

    if args.map_type == "folium":
        make_folium_map(gdf, output_html)
    elif args.map_type == "kepler":
        make_kepler_map(gdf, output_html)
    else:
        raise ValueError("{args.map_type=} not recognised.")

    webbrowser.open(
        ensure_path_to_file(Path(output_html))
    )

    print(f"Saved {output_html}")


if __name__ == "__main__":
  main()
