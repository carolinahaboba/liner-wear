"""Reader for RedLux .redx scan files (layout reverse-engineered).

    zip { measureditem.xml, Results/<name>.red }
    .red = text header lines ... "[SOD]\\r\\n" then
           float64 xyz  [nv, 3]
           int32  tri   [nf, 3]
           float64 prop [nv] for each "VertexProperty:" line, in header order
           4 trailing bytes
"""
import zipfile
from pathlib import Path

import numpy as np

SOD = b"[SOD]\r\n"


def read_redx(path):
    """Return dict(name, points[nv,3], faces[nf,3], props{name: array}, header{})."""
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        red = [n for n in z.namelist() if n.lower().endswith(".red")]
        if not red:
            raise ValueError(f"{path.name}: no .red file inside the archive")
        data = z.read(red[0])

    s = data.find(SOD)
    if s < 0:
        raise ValueError(f"{path.name}: no [SOD] marker; not a RedLux binary scan")
    header, props_names = {}, []
    for line in data[:s].decode("utf-8", "replace").splitlines():
        key, _, val = line.partition(":")
        if key == "VertexProperty":
            props_names.append(val.strip().split("|")[0])
        elif key:
            header[key.strip()] = val.strip()
    if header.get("Binary") != "1":
        raise ValueError(f"{path.name}: only binary .red files are supported")

    nv, nf = int(header["Vertices"]), int(header["Faces"])
    o = s + len(SOD)
    need = nv * 24 + nf * 12 + len(props_names) * nv * 8
    if len(data) - o < need:
        raise ValueError(f"{path.name}: unexpected layout ({len(data) - o} bytes of data, expected {need})")

    pts = np.frombuffer(data, "<f8", nv * 3, o).reshape(nv, 3); o += nv * 24
    tri = np.frombuffer(data, "<i4", nf * 3, o).reshape(nf, 3); o += nf * 12
    if tri.min() < 0 or tri.max() >= nv:
        raise ValueError(f"{path.name}: face indices out of range; layout not understood")
    props = {}
    for n in props_names:
        props[n] = np.frombuffer(data, "<f8", nv, o); o += nv * 8
    return dict(name=path.stem, points=pts, faces=tri, props=props, header=header)


def write_redx(path, points, faces, props=None):
    """Write a minimal binary .redx (used by the tests to make synthetic scans)."""
    props = props or {}
    lines = ["RedLux V1.1", "Binary: 1", f"Vertices: {len(points)}"]
    lines += [f"VertexProperty: {k}|0|units|0" for k in props]
    lines += [f"Faces: {len(faces)}", "Individual Scans: 1"]
    body = ("\r\n".join(lines) + "\r\n").encode() + SOD
    body += np.ascontiguousarray(points, "<f8").tobytes() + np.ascontiguousarray(faces, "<i4").tobytes()
    for v in props.values():
        body += np.ascontiguousarray(v, "<f8").tobytes()
    body += b"\0\0\0\0"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("measureditem.xml", "<MeasuredItem/>")
        z.writestr(f"Results/{Path(path).stem}.red", body)


def good_vertex_mask(scan, lo=1, hi=4095):
    """RedLux default filter: sensor intensity outside 1..4095 is bad."""
    inten = scan["props"].get("Sensor Intensity")
    if inten is None:
        return np.ones(len(scan["points"]), bool)
    return (inten >= lo) & (inten <= hi)


def outward_normal_sum(points, faces):
    """Area-weighted sum of face normals (scan faces point towards the scanner)."""
    p = points
    return np.cross(p[faces[:, 1]] - p[faces[:, 0]], p[faces[:, 2]] - p[faces[:, 0]]).sum(0)
