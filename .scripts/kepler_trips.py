#!/usr/bin/env python
"""
Creates a quick trips visual with kepler.
"""
import argparse
from pathlib import Path
import geopandas as gpd
import pandas as pd
from keplergl import KeplerGl
from shapely.geometry import LineString


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_parquet", type=Path)
    parser.add_argument("--time-col", default="timestamp")
    parser.add_argument("--lat-col", default="latitude")
    parser.add_argument("--lon-col", default="longitude")
    parser.add_argument("--trip-id-col", default="trip_id")
    parser.add_argument("--output-file", type=Path, default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = args.output_file or args.input_parquet.with_suffix(".html")
    df = (
        pd.read_parquet(args.input_parquet)
        .transform(lambda df:
            df.assign(_epoch=pd.to_datetime(df[args.time_col], utc=True)
            .astype("int64") // 10**6))
    )
    features = []
    for trip_id, group in df.groupby(args.trip_id_col, sort=False):
        group = group.sort_values(args.time_col)
        coords = [
            [float(lon), float(lat), 0.0, int(time)]
            for lon, lat, time in zip(group[args.lon_col],
                                    group[args.lat_col],
                                    group["_epoch"])
        ]
        if len(coords) >= 2:
            features.append(
                {
                    "type": "Feature",
                    "properties": {args.trip_id_col: trip_id},
                    "geometry": {"type": "LineString", "coordinates": coords},
                }
            )

    geojson = {"type": "FeatureCollection", "features": features}
    kepler_map = KeplerGl()
    kepler_map.add_data(data=geojson, name="trips")
    kepler_map.save_to_html(file_name=str(output_path), center_map=True)


if __name__ == "__main__":
    main()
