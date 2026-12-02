#!/usr/bin/env python
"""
Generic osmium utility functions for OSM data processing.
Handles geometry extraction from nodes, ways, areas, and route relations.
"""
from collections import defaultdict
from typing import Optional

import geopandas as gpd
import osmium
import shapely
from shapely.geometry import MultiLineString
from shapely.geometry.base import BaseGeometry
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

_WKB = osmium.geom.WKBFactory()


def _to_wkb(obj) -> Optional[str]:
    """Return WKB hex for a node, open way, or area; None for closed ways/others."""
    if obj.is_way() and obj.is_closed():
        return None
    try:
        if obj.is_node():
            return _WKB.create_point(obj)
        if obj.is_way():
            return _WKB.create_linestring(obj)
        if obj.is_area():
            return _WKB.create_multipolygon(obj)
    except (RuntimeError, ValueError):
        return None
    return None


def get_geometry(obj) -> Optional[BaseGeometry]:
    """Convert an OSM node, open way, or area to a shapely geometry via WKB."""
    wkb = _to_wkb(obj)
    if not wkb:
        return None
    try:
        return shapely.from_wkb(wkb)
    except (TypeError, ValueError):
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


def _build_prefilter(categories):
    """Build a C++ TagFilter (or KeyFilter if any matcher uses '*') as a superset pre-filter."""
    pairs, keys = set(), set()
    has_wildcard = False
    for matchers in categories.values():
        for matcher in matchers:
            if not matcher:
                return osmium.filter.EmptyTagFilter()
            # Pick one selective key/value per matcher; any matching object must have it.
            k, v = next(
                ((k, v) for k, v in matcher.items() if k != "type" and v != "yes"),
                next(iter(matcher.items())),
            )
            keys.add(k)
            if v == "*":
                has_wildcard = True
            else:
                pairs.add((k, v))
    if not keys:
        return osmium.filter.EmptyTagFilter()
    return osmium.filter.KeyFilter(*keys) if has_wildcard else osmium.filter.TagFilter(*pairs)


def _compile_matcher(categories):
    """Compile recipe categories into an O(tags) matcher for osmium TagLists."""
    exact = defaultdict(list)
    wildcard = defaultdict(list)
    multi = []
    order = {cat: i for i, cat in enumerate(categories)}

    for cat, matchers in categories.items():
        for matcher in matchers:
            if len(matcher) == 1:
                k, v = next(iter(matcher.items()))
                (wildcard[k] if v == "*" else exact[(k, v)]).append(cat)
            else:
                multi.append((cat, matcher))

    def match(tags) -> list[str]:
        matched = []
        seen = set()
        for tag in tags:
            for cat in exact.get((tag.k, tag.v), ()):
                if cat not in seen:
                    seen.add(cat)
                    matched.append(cat)
            for cat in wildcard.get(tag.k, ()):
                if cat not in seen:
                    seen.add(cat)
                    matched.append(cat)
        for cat, matcher in multi:
            if cat not in seen and all(
                k in tags and (v == "*" or tags[k] == v) for k, v in matcher.items()
            ):
                seen.add(cat)
                matched.append(cat)
        if len(matched) > 1:
            matched.sort(key=order.__getitem__)
        return matched

    return match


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
    )

    way_ids_seen, way_wkbs = [], []
    for way in processor:
        try:
            way_wkbs.append(_WKB.create_linestring(way))
            way_ids_seen.append(way.id)
        except (RuntimeError, ValueError):
            continue

    way_geoms = {}
    if way_wkbs:
        for wid, geom in zip(way_ids_seen, shapely.from_wkb(way_wkbs)):
            if is_valid_geometry(geom):
                way_geoms[wid] = geom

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
    prefilter = _build_prefilter(categories)
    match = _compile_matcher(categories)

    processor = (
        osmium.FileProcessor(str(pbf_path))
        .with_areas(prefilter)
        .with_filter(prefilter)
    )

    pending = []
    wkbs = []
    matched_relations = []
    with logging_redirect_tqdm():
        for obj in tqdm(processor, desc="Scanning OSM objects", unit="obj", mininterval=0.5):
            if obj.is_relation():
                # Multipolygon/boundary relations are already emitted as Area objects.
                if obj.tags.get("type") in ("multipolygon", "boundary"):
                    continue
                matched = match(obj.tags)
                if matched:
                    way_ids = [m.ref for m in obj.members if m.type == "w"]
                    matched_relations.append((obj.id, matched, way_ids))
                continue

            if obj.is_way() and obj.is_closed():
                continue

            matched = match(obj.tags)
            if not matched:
                continue

            wkb = _to_wkb(obj)
            if wkb:
                pending.append((obj.id, obj.type_str(), matched))
                wkbs.append(wkb)

    features = []
    if wkbs:
        for (obj_id, obj_type, matched), geom in zip(pending, shapely.from_wkb(wkbs)):
            if is_valid_geometry(geom):
                features.append({
                    "id": obj_id,
                    "type": obj_type,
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

