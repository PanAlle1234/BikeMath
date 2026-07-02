"""
Costruzione di un file GPX a partire dagli stream di un'attivita' Strava.

La Strava API non espone un endpoint GPX diretto, ma fornisce gli stream
(latlng, altitude, time, heartrate, cadence, watts). Da questi ricostruiamo
un GPX 1.1 standard, con le estensioni Garmin TrackPointExtension per
frequenza cardiaca e cadenza (lette dalla maggior parte dei tool).

Uso:
    from gpx_builder import build_gpx
    gpx_text = build_gpx(streams, start_date="2024-05-01T07:30:00Z", name="Giro")
"""

from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape


def _parse_start(start_date):
    """Converte la start_date ISO di Strava in datetime aware (UTC)."""
    if start_date is None:
        return None
    # Strava usa formati tipo "2024-05-01T07:30:00Z"
    txt = start_date.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _stream_data(streams, key):
    """Estrae la lista 'data' di uno stream (formato key_by_type=true)."""
    s = streams.get(key)
    if isinstance(s, dict):
        return s.get("data")
    return None


def build_gpx(streams, start_date=None, name="Attività Strava"):
    """
    Costruisce il testo GPX dagli stream.

    streams: dict restituito da get_activity_streams (key_by_type=true).
    start_date: ISO string dell'inizio attivita' (per i timestamp assoluti).
    name: nome della traccia.

    Ritorna una stringa XML, o None se mancano le coordinate GPS.
    """
    latlng = _stream_data(streams, "latlng")
    if not latlng:
        return None  # senza GPS non si puo' costruire una traccia

    altitude = _stream_data(streams, "altitude")
    times = _stream_data(streams, "time")          # secondi dall'inizio
    heartrate = _stream_data(streams, "heartrate")
    cadence = _stream_data(streams, "cadence")

    start_dt = _parse_start(start_date)

    header = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="BikeMath" '
        'xmlns="http://www.topografix.com/GPX/1/1" '
        'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">\n'
        f"  <trk>\n    <name>{escape(str(name))}</name>\n    <trkseg>\n"
    )

    parts = [header]
    for i, point in enumerate(latlng):
        lat, lon = point[0], point[1]
        parts.append(f'      <trkpt lat="{lat}" lon="{lon}">\n')

        if altitude is not None and i < len(altitude):
            parts.append(f"        <ele>{altitude[i]}</ele>\n")

        if start_dt is not None and times is not None and i < len(times):
            t = start_dt + timedelta(seconds=int(times[i]))
            parts.append(f"        <time>{t.strftime('%Y-%m-%dT%H:%M:%SZ')}</time>\n")

        # estensioni FC / cadenza
        hr_val = heartrate[i] if (heartrate is not None and i < len(heartrate)) else None
        cad_val = cadence[i] if (cadence is not None and i < len(cadence)) else None
        if hr_val is not None or cad_val is not None:
            parts.append("        <extensions>\n          <gpxtpx:TrackPointExtension>\n")
            if hr_val is not None:
                parts.append(f"            <gpxtpx:hr>{int(hr_val)}</gpxtpx:hr>\n")
            if cad_val is not None:
                parts.append(f"            <gpxtpx:cad>{int(cad_val)}</gpxtpx:cad>\n")
            parts.append("          </gpxtpx:TrackPointExtension>\n        </extensions>\n")

        parts.append("      </trkpt>\n")

    parts.append("    </trkseg>\n  </trk>\n</gpx>\n")
    return "".join(parts)
