#!/usr/bin/env python
"""
Collates files from a glob-path string, compatible with the bods national
archive (https://data.datalibrary.uk/transport/BODS-ARCHIVE/).
"""
import os
import sys
import zipfile
import argparse
from glob import glob
from datetime import date, time, datetime as dt

from google.transit import gtfs_realtime_pb2
import polars as pl


SCHEMA = {
    "id": pl.datatypes.String,          # 0
    "trip_id": pl.datatypes.String,     # 1
    "start_date": pl.datatypes.Date,    # 2
    "start_time": pl.datatypes.Time,    # 3
    "route_id": pl.datatypes.String,    # 4
    "latitude": pl.datatypes.Float64,   # 5
    "longitude": pl.datatypes.Float64,  # 5
    "bearing": pl.datatypes.Float64,    # 6
    "timestamp": pl.datatypes.Int64,    # 7
    "vehicle_id": pl.datatypes.String   # 8
}

MIN_TRIP_DEFAULT = 2  # 10*0.5 = 5 min feed

KEYS = list(SCHEMA.keys())
DUPES = KEYS[1:]   # Complete duplicates
NULLS = KEYS[1:5]  # route, date & time (start)
NO_MOVE = KEYS[5:7] + [KEYS[1]]  # lat, long and trip
UK_BBOX = '-7.572,49.960,1.682,58.635'


def parse_bbox(value):
    parts = value.split(",")
    if len(parts) != 4:
        raise argparse.ArgumentTypeError(
            f"Expected 4 comma-separated values, got {len(parts)}"
        )
    return tuple(map(float, parts))


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description=__doc__
    )
    parser.add_argument(
        "glob_path", help="Path to glob *.zip files.", type=str
    )
    parser.add_argument(
        "output_csv", help="Path to output csv file.", type=str
    )
    parser.add_argument(
        "--parquet",
        action="store_true",
        help=(
            "Optionally compress the output to parquet after processing. "
            "Running this script on an already created output.csv with this "
            "flag has the same effect."
        )
    )
    parser.add_argument(
        "--sanitise",
        action="store_true",
        help=(
            "Optionally clean the output by the following steps (in order):\n"
            "    1. Dropping duplicates, across all fields bar `id`.\n"
            "    2. Dropping pings with exact same locations per trip.\n"
            "    3. Drop rows with null trip_id OR all null start_date,\n"
            "       start_time and route_id.\n"
            "    4. Greater than two pings recorded.\n"
        )
    )
    parser.add_argument(
        "--bbox",
        help=(
            "Drops pings not within this bounding box. By default, a "
            "reasonable UK bounding box is used. Expected format & default:\n"
            "    '<MIN_LON>,<MIN_LAT>,<MAX_LON>,<MAX_LAT>'\n"
            "    '-7.572,49.960,1.682,58.635'"
        ),
        nargs='?',
        default=UK_BBOX,
        type=parse_bbox,
    )
    return parser.parse_args(argv)


def parse_date(date: str) -> date | None:
    if not (date == ''):
        return dt.strptime(date, "%Y%m%d").date()
    return None


def parse_time(time: str) -> time | None:
    if not (time == ''):
        return dt.strptime(time, "%H:%M:%S").time()
    return None


def process_feed_string(
    feed,
    min_lon: float=-1000,
    min_lat: float=-1000,
    max_lon: float=1000,
    max_lat: float=1000
) -> pl.DataFrame:
    rows = []
    for entity in feed.entity:
        v = entity.vehicle
        rows.append((
            entity.id or None,
            v.trip.trip_id or None,
            parse_date(v.trip.start_date),
            parse_time(v.trip.start_time),
            v.trip.route_id or None,
            v.position.latitude,
            v.position.longitude,
            v.position.bearing,
            v.timestamp,
            v.vehicle.id or None,
        ))

    return (
        pl.DataFrame(rows, schema=SCHEMA, orient="row")
        .filter(pl.col('longitude') > min_lon)
        .filter(pl.col('latitude') > min_lat)
        .filter(pl.col('longitude') < max_lon)
        .filter(pl.col('latitude') < max_lat)
    )


def csv_to_parquet(
    csv_path: str,
    sanitise: bool=False,
    min_trips: int=MIN_TRIP_DEFAULT
) -> None:
    parquet_path = os.path.splitext(csv_path)[0] + ".parquet"
    df = pl.scan_csv(csv_path, schema=SCHEMA)\
        .with_columns(pl.from_epoch('timestamp', time_unit='s'))

    if sanitise:
        df = (
            df
            .unique(DUPES)
            .unique(NO_MOVE)
            .filter(
                pl.col("trip_id").is_not_null()
                | pl.all_horizontal(pl.col(NULLS).is_not_null())
            )
            .filter(
                pl.col('trip_id')
                .len().over('trip_id') > min_trips
            )
            .sort(by=['trip_id', 'route_id', 'timestamp'])
        )

    df.sink_parquet(parquet_path)
    os.unlink(csv_path)


def main(argv=None):
    args = parse_args(argv)
    paths = sorted(glob(args.glob_path))

    if os.path.exists(args.output_csv) and args.parquet:
        csv_to_parquet(args.output_csv, args.sanitise)
        return 0

    if len(paths) < 1:
        raise ValueError(f"Given glob is incorrect. {args.glob_path=}")

    include_header = True
    with open(args.output_csv, "ab") as out_f:
        for path in paths:
            print(path)
            feed = gtfs_realtime_pb2.FeedMessage()
            with zipfile.ZipFile(path, "r") as f:
                feed.ParseFromString(f.read("gtfsrt.bin"))

            df = process_feed_string(feed, *args.bbox)
            if df.is_empty():
                continue

            df.write_csv(out_f, include_header=include_header)
            include_header = False

    if args.parquet:
         csv_to_parquet(args.output_csv, args.sanitise)

    return 0


if __name__ == "__main__":
    main()
