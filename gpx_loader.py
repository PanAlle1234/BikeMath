"""
Caricamento di un file GPX per estrarre distanza cumulata e quota.

Usa solo la libreria standard (xml.etree) per non aggiungere dipendenze.
Restituisce array numpy di distanza [m] e quota [m] lungo la traccia.
"""

import math
import xml.etree.ElementTree as ET

import numpy as np

GPX_NS = {"": "http://www.topografix.com/GPX/1/1"}


def _haversine(lat1, lon1, lat2, lon2):
    """Distanza in metri tra due punti GPS (formula di Haversine)."""
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def load_gpx(filepath):
    """
    Carica un file GPX e restituisce (distance_m, altitude_m).

    distance_m : array numpy di distanza cumulata [m] (parte da 0).
    altitude_m : array numpy di quota [m].

    Funziona con GPX 1.1 standard (trk/trkseg/trkpt con ele).
    """
    tree = ET.parse(filepath)
    root = tree.getroot()

    # gestisci namespace GPX 1.1
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"

    points = root.findall(f".//{ns}trkpt")
    if not points:
        raise ValueError(f"Nessun trkpt trovato in {filepath}")

    lats, lons, eles = [], [], []
    for pt in points:
        lats.append(float(pt.get("lat")))
        lons.append(float(pt.get("lon")))
        ele_tag = pt.find(f"{ns}ele")
        eles.append(float(ele_tag.text) if ele_tag is not None else 0.0)

    # distanza cumulata con Haversine
    dist = [0.0]
    for i in range(1, len(lats)):
        d = _haversine(lats[i - 1], lons[i - 1], lats[i], lons[i])
        dist.append(dist[-1] + d)

    return np.array(dist), np.array(eles)


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "salita-al-passo-dello-stelvio-da-bormio.gpx"
    d, h = load_gpx(path)
    print(f"File: {path}")
    print(f"Punti: {len(d)}")
    print(f"Distanza: {d[-1]/1000:.2f} km")
    print(f"Dislivello: {h[-1]-h[0]:.0f} m")
    print(f"Pendenza media: {(h[-1]-h[0])/d[-1]*100:.1f}%")
    print(f"Quota min: {h.min():.0f} m, max: {h.max():.0f} m")
