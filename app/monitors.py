"""Resolve the requested view against the physical layout and approved portal streams."""

SCOPES = ("Shared", "Left", "Right", "Both")


def select_streams(streams, layout, scope):
    if scope not in SCOPES:
        raise ValueError("Choose Shared, Left, Right or Both.")
    if scope == "Shared":
        return streams
    # Prefer the full GDK layout. A single shared right-hand monitor must never
    # become the left monitor just because it was the first portal stream.
    origins = sorted(layout)
    if len(origins) != 2 or origins[0][0] == origins[1][0]:
        raise ValueError("Left and Right require a horizontal two-monitor layout.")
    positions = {
        tuple(props["position"]): (node, props)
        for node, props in streams
        if props.get("position") is not None
    }
    wanted = origins if scope == "Both" else [origins[int(scope == "Right")]]
    if not all(pt in positions for pt in wanted):
        raise ValueError(
            f"{scope} unavailable in the GNOME grant. Uncheck Remember GNOME sharing and choose both."
        )
    return [positions[pt] for pt in wanted]
