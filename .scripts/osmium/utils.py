#!/usr/bin/env python
"""
Generic osmium utility functions for OSM data processing.
Handles geometry extraction from nodes, ways, areas, and route relations.
"""
from collections import defaultdict
from typing import Optional

import geopandas as gpd
import osmium
from shapely.geometry import MultiLineString, shape
from shapely.geometry.base import BaseGeometry
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm


def get_geometry(obj) -> Optional[BaseGeometry]:
    """
    Convert an OSM object to a shapely geometry via its ``__geo_interface__``.

    Requires the FileProcessor to run with ``.with_areas()`` and the
    ``GeoInterfaceFilter`` (which attaches ``__geo_interface__`` to each
    object). With that pipeline:

    - Nodes     -> Point
    - Open ways -> LineString
    - Areas     -> Polygon / MultiPolygon
      (assembled from closed ways and multipolygon/boundary relations)

    Closed ways return ``None`` because the area handler re-emits them as
    separate Area objects; skipping them here avoids double counting. Plain
    (non-area) relations and objects without a geometry also return ``None``.
    """
    # Closed ways are represented via their Area object instead.
    if obj.is_way() and obj.is_closed():
        return None

    geo = getattr(obj, "__geo_interface__", None)
    if not geo:
        return None

    try:
        return shape(geo["geometry"])
    except (KeyError, TypeError, ValueError):
        return None


def is_valid_geometry(geom) -> bool:
    """Check if a geometry is valid and non-empty."""
    return geom is not None and not geom.is_empty


def match_categories(tags, categories) -> list[str]:
    """Return the category names whose tag matchers ``tags`` satisfies."""
    matched = []
    for category, matchers in categories.items():
        for matcher in matchers:
            if all(
                key in tags and (value == "*" or tags[key] == value)
                for key, value in matcher.items()
            ):
                matched.append(category)
                break  # category matched; move to the next one
    return matched


def _assemble_relation_geometries(pbf_path, matched_relations) -> list[dict]:
    """Resolve member way geometries for matched non-area relations."""
    needed_way_ids = {wid for _, _, wids in matched_relations for wid in wids}
    if not needed_way_ids:
        return []

    processor = (
        osmium.FileProcessor(str(pbf_path))
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
        .with_filter(osmium.filter.IdFilter(needed_way_ids).enable_for(osmium.osm.WAY))
        .with_filter(osmium.filter.GeoInterfaceFilter().enable_for(osmium.osm.WAY))
    )

    way_geoms = {}
    for way in processor:
        geo = getattr(way, "__geo_interface__", None)
        if not geo:
            continue
        try:
            geom = shape(geo["geometry"])
        except (KeyError, TypeError, ValueError):
            continue
        if is_valid_geometry(geom):
            way_geoms[way.id] = geom

    rows = []
    for rel_id, matched, way_ids in matched_relations:
        lines = [way_geoms[wid] for wid in way_ids if wid in way_geoms]
        if not lines:
            continue
        geom = lines[0] if len(lines) == 1 else MultiLineString(lines)
        rows.append({
            "id": rel_id,
            "type": "r",
            "categories": matched,
            "geometry": geom,
        })
    return rows


def extract_features(pbf_path, categories) -> gpd.GeoDataFrame:
    """
    Scan an OSM PBF file and return all features matching a recipe config.

    Parameters
    ----------
    pbf_path:
        Path to the OSM PBF file.
    categories:
        Recipe mapping ``{category_name: [{key: value, ...}, ...]}``. A
        ``value`` of ``"*"`` matches any value for that key; multiple keys in
        one matcher are ANDed.

    Returns
    -------
    geopandas.GeoDataFrame
        Columns ``id``, ``type``, ``categories`` (list of matched category
        names) and ``geometry`` (EPSG:4326). Nodes become points, open ways
        linestrings, areas (multi)polygons, and non-area relations
        (multi)linestrings assembled from their member ways.
    """
    processor = (
        osmium.FileProcessor(str(pbf_path))
        .with_areas()  # assemble polygons from closed ways and relations
        .with_filter(osmium.filter.EmptyTagFilter())
        .with_filter(
            osmium.filter.GeoInterfaceFilter()
            .enable_for(osmium.osm.NODE | osmium.osm.WAY | osmium.osm.AREA)
        )
    )

    features = []
    matched_relations = []
    with logging_redirect_tqdm():
        for obj in tqdm(processor, desc="Scanning OSM objects", unit="obj"):
            if obj.is_relation():
                # Multipolygon/boundary relations are already emitted as Area objects.
                if obj.tags.get("type") in ("multipolygon", "boundary"):
                    continue
                matched = match_categories(obj.tags, categories)
                if matched:
                    way_ids = [m.ref for m in obj.members if m.type == "w"]
                    matched_relations.append((obj.id, matched, way_ids))
                continue

            geom = get_geometry(obj)
            if not is_valid_geometry(geom):
                continue

            matched = match_categories(obj.tags, categories)
            if matched:
                features.append({
                    "id": obj.id,
                    "type": obj.type_str(),
                    "categories": matched,
                    "geometry": geom,
                })

    if matched_relations:
        features.extend(_assemble_relation_geometries(pbf_path, matched_relations))

    if not features:
        return gpd.GeoDataFrame(
            columns=["id", "type", "categories", "geometry"],
            geometry="geometry",
            crs=4326,
        )

    return gpd.GeoDataFrame(features, crs=4326)


extract_pois = extract_features


def get_rel_membership(gdf: "gpd.GeoDataFrame", pbf_file: str) -> "gpd.GeoDataFrame":
    """
    Add relation membership information to a GeoDataFrame.

    Creates a mapping of way/node IDs to relation IDs, then adds a 'relation_id' column
    to the GeoDataFrame showing which relations each object belongs to.

    Parameters
    ----------
    gdf:
        GeoDataFrame with 'id' and 'type' columns
    pbf_file:
        Path to the OSM PBF file

    Returns
    -------
    geopandas.GeoDataFrame
        GeoDataFrame with added 'relation_id' column (lists of IDs)
    """

    # Build membership mapping
    members = defaultdict(list)
    processor = (
        osmium.FileProcessor(pbf_file)
        .with_filter(osmium.filter.EntityFilter(osmium.osm.RELATION))
    )

    for relation in processor:
        for member in relation.members:
            # Store relation ID for each member
            key = (member.type, member.ref)  # (type, id)
            members[key].append(relation.id)

    # Add relation_id column to GeoDataFrame
    def get_relations(row):
        obj_type = row['type']
        obj_id = row['id']

        # Map object type to OSM member type code
        type_code = 'n' if obj_type == 'node' else 'w' if obj_type == 'way' else None

        if type_code:
            return members.get((type_code, obj_id), [])
        return []

    gdf['relation_id'] = gdf.apply(get_relations, axis=1)

    return gdf

