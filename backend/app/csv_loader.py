"""
CSV loading and cleaning with Pandas.

Pipeline (each step removes invalid rows and records the reason):
  1. Read every column as text (no silent type guessing).
  2. Check the required columns are present.
  3. Trim whitespace; empty cells become missing values.
  4. Remove rows with missing required values.
  5. Convert coordinates to numbers (decimal commas accepted).
  6. Reject coordinates outside the valid lat/lon range.
  7. Reject coordinates outside Portugal (mainland, Madeira, Azores).
  8. Validate the category against the allowed list.
  9. Remove duplicates (same id, same name+district, same coordinates).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd

from app.config import ALLOWED_CATEGORIES, PORTUGAL_BOUNDS
from app.models import CleaningReport, Location, RejectedRow

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS: tuple[str, ...] = ("id", "name", "district", "category", "latitude", "longitude")
COORDINATE_DECIMALS = 4  # about 11 m precision; also gives stable cache keys
_ROW = "_row_number"  # helper column that remembers the original row position


class CsvValidationError(Exception):
    """Raised when the CSV cannot be used at all (missing file/columns, no valid rows)."""


def _text_or_none(value: object) -> str | None:
    return None if value is None or pd.isna(value) else str(value)


def _reject(
    df: pd.DataFrame,
    mask: pd.Series,
    reason: Callable[[pd.Series], str],
    rejected: list[RejectedRow],
) -> pd.DataFrame:
    """Remove the rows selected by ``mask`` and record why they were removed."""
    if not mask.any():
        return df
    for _, row in df[mask].iterrows():
        rejected.append(
            RejectedRow(
                row_number=int(row[_ROW]),
                id=_text_or_none(row.get("id")),
                name=_text_or_none(row.get("name")),
                reason=reason(row),
            )
        )
    return df.loc[~mask].copy()


def _read_raw_csv(csv_path: Path) -> pd.DataFrame:
    if not csv_path.is_file():
        raise CsvValidationError(f"Locations CSV not found: {csv_path}")
    try:
        # dtype=str + na_filter=False: read everything as text, so values such as
        # "NA" or "" are not silently converted; we decide what counts as missing.
        # utf-8-sig accepts files saved by Excel with a byte-order mark.
        return pd.read_csv(csv_path, dtype=str, encoding="utf-8-sig", na_filter=False, skip_blank_lines=True)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise CsvValidationError(f"Could not parse {csv_path.name}: {exc}") from exc


def load_locations(csv_path: Path) -> tuple[pd.DataFrame, CleaningReport]:
    """Read, validate and clean the locations CSV.

    Returns the clean DataFrame (columns = REQUIRED_COLUMNS) and a report of
    every rejected row. Raises CsvValidationError if the file is unusable.
    """
    raw = _read_raw_csv(csv_path)

    # Normalise header names (" Latitude " -> "latitude") and check required columns.
    raw.columns = [str(col).strip().lower() for col in raw.columns]
    missing_columns = [col for col in REQUIRED_COLUMNS if col not in raw.columns]
    if missing_columns:
        raise CsvValidationError(f"CSV is missing required column(s): {', '.join(missing_columns)}")

    rows_read = len(raw)
    df = raw[list(REQUIRED_COLUMNS)].copy()
    df[_ROW] = range(1, rows_read + 1)
    rejected: list[RejectedRow] = []

    # Trim whitespace and turn empty strings into proper missing values.
    for col in REQUIRED_COLUMNS:
        df[col] = df[col].astype("string").str.strip().replace("", pd.NA)

    # Step 4: missing required values.
    df = _reject(
        df,
        df[list(REQUIRED_COLUMNS)].isna().any(axis=1),
        lambda r: "missing value(s): " + ", ".join(c for c in REQUIRED_COLUMNS if pd.isna(r[c])),
        rejected,
    )

    # Step 5: numeric conversion. A decimal comma ("38,72") is accepted.
    lat = pd.to_numeric(df["latitude"].str.replace(",", ".", regex=False), errors="coerce")
    lon = pd.to_numeric(df["longitude"].str.replace(",", ".", regex=False), errors="coerce")
    non_numeric = lat.isna() | lon.isna()
    df = _reject(
        df,
        non_numeric,
        lambda r: f"non-numeric coordinates (latitude={r['latitude']!r}, longitude={r['longitude']!r})",
        rejected,
    )
    df["latitude"] = lat[~non_numeric].astype("float64")
    df["longitude"] = lon[~non_numeric].astype("float64")

    # Step 6: values that are not valid coordinates anywhere on Earth.
    df = _reject(
        df,
        ~(df["latitude"].between(-90, 90) & df["longitude"].between(-180, 180)),
        lambda r: f"invalid coordinates (latitude={r['latitude']}, longitude={r['longitude']})",
        rejected,
    )

    # Step 7: valid coordinates, but not in Portugal.
    b = PORTUGAL_BOUNDS
    df = _reject(
        df,
        ~(df["latitude"].between(b.lat_min, b.lat_max) & df["longitude"].between(b.lon_min, b.lon_max)),
        lambda r: f"coordinates outside Portugal (latitude={r['latitude']}, longitude={r['longitude']})",
        rejected,
    )

    # Step 8: category validation (case-insensitive).
    df["category"] = df["category"].str.lower()
    df = _reject(
        df,
        ~df["category"].isin(ALLOWED_CATEGORIES),
        lambda r: f"invalid category '{r['category']}' (allowed: {', '.join(ALLOWED_CATEGORIES)})",
        rejected,
    )

    # Step 9: duplicates. The first occurrence is kept in each case.
    df["id"] = df["id"].str.upper()
    df = _reject(df, df["id"].duplicated(keep="first"), lambda r: f"duplicate id '{r['id']}'", rejected)

    name_key = df["name"].str.casefold() + "|" + df["district"].str.casefold()
    df = _reject(
        df,
        name_key.duplicated(keep="first"),
        lambda r: f"duplicate location '{r['name']}' in district '{r['district']}'",
        rejected,
    )

    df["latitude"] = df["latitude"].round(COORDINATE_DECIMALS)
    df["longitude"] = df["longitude"].round(COORDINATE_DECIMALS)
    coord_key = df["latitude"].astype(str) + "|" + df["longitude"].astype(str)
    df = _reject(
        df,
        coord_key.duplicated(keep="first"),
        lambda r: f"duplicate coordinates ({r['latitude']}, {r['longitude']})",
        rejected,
    )

    # Final types: plain Python strings and float64 coordinates.
    for col in ("id", "name", "district", "category"):
        df[col] = df[col].astype(str)
    df = df[list(REQUIRED_COLUMNS)].reset_index(drop=True)

    if df.empty:
        raise CsvValidationError(f"{csv_path.name} contains no valid locations after cleaning")

    rejected.sort(key=lambda row: row.row_number)
    report = CleaningReport(
        source=csv_path.name,
        rows_read=rows_read,
        rows_valid=len(df),
        rows_rejected=len(rejected),
        rejected=rejected,
    )
    logger.info(
        "Loaded %s: %d rows read, %d valid, %d rejected",
        csv_path.name, report.rows_read, report.rows_valid, report.rows_rejected,
    )
    for row in rejected:
        logger.warning("CSV row %d rejected (%s): %s", row.row_number, row.id, row.reason)
    return df, report


def dataframe_to_locations(df: pd.DataFrame) -> list[Location]:
    """Convert the clean DataFrame into immutable Location objects."""
    return [
        Location(
            id=str(row.id),
            name=str(row.name),
            district=str(row.district),
            category=str(row.category),
            latitude=float(row.latitude),
            longitude=float(row.longitude),
        )
        for row in df.itertuples(index=False)
    ]


def compute_locations_hash(locations: Sequence[Location]) -> str:
    """Fingerprint of the location set. If the CSV changes, the cache is invalidated."""
    canonical = "\n".join(f"{loc.id}|{loc.latitude:.4f}|{loc.longitude:.4f}" for loc in locations)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
