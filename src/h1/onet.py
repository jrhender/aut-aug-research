"""O*NET crosswalk: task statements to Generalized Work Activities."""


def gwa_id_from_dwa(dwa_id: str) -> str:
    """Return the GWA element ID containing a DWA element ID.

    O*NET element IDs are hierarchical: the GWA is the five-component
    prefix of its DWA. Raises ValueError on anything not shaped like a DWA.
    """
    parts = dwa_id.split(".")
    if len(parts) != 7:
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    if not parts[5].startswith("I") or not parts[6].startswith("D"):
        raise ValueError(f"not a DWA element ID: {dwa_id!r}")
    return ".".join(parts[:5])
