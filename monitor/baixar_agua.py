"""Baixa do OpenStreetMap (Overpass) os corpos d'água interiores (lagunas, lagos, baías) que
tocam os setores do mar e imprime um GeoJSON simplificado no log (CSV_INICIO/CSV_FIM).
Uso: python -m monitor.baixar_agua"""
import json
import time

import requests
from shapely.geometry import LineString, mapping, shape
from shapely.ops import linemerge, polygonize, unary_union

from . import config

BBOX = "-29.7,-49.8,-25.1,-47.5"
Q = f"""[out:json][timeout:180];
(way["natural"="water"]({BBOX});relation["natural"="water"]({BBOX});
 way["natural"="bay"]({BBOX});relation["natural"="bay"]({BBOX}););out geom;"""
SERVIDORES = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
              "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]


def baixar():
    for url in SERVIDORES:
        for t in range(2):
            try:
                r = requests.post(url, data={"data": Q}, timeout=240,
                                  headers={"User-Agent": "monitor-floracoes/1.0 (IMA SC, pesquisa)"})
                if r.ok and r.text.startswith("{"):
                    return r.json()
                print(f"# {url}: {r.status_code}")
            except requests.RequestException as e:
                print(f"# {url}: {e}")
            time.sleep(10)
    raise SystemExit("Overpass indisponível")


def main():
    mar = unary_union([shape(z["geometry"]) for z in config.zonas() if z["properties"]["tipo"] == "mar"])
    j = baixar()
    polys = []
    for e in j["elements"]:
        tags = e.get("tags", {})
        if e["type"] == "way" and e.get("geometry") and len(e["geometry"]) > 3:
            pts = [(p["lon"], p["lat"]) for p in e["geometry"]]
            if pts[0] == pts[-1]:
                polys += [(tags.get("name", ""), p) for p in polygonize([LineString(pts)])]
        elif e["type"] == "relation":
            linhas = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                      for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
            if linhas:
                polys += [(tags.get("name", ""), p) for p in polygonize(linemerge(linhas))]
    saida = []
    for nome, p in polys:
        p = p.buffer(0)
        if p.is_empty or p.area < 2e-5 or not p.intersects(mar):          # ~0,2 km²
            continue
        saida.append({"type": "Feature", "properties": {"nome": nome},
                      "geometry": mapping(p.simplify(0.0015, preserve_topology=True))})
    print(f"# {len(polys)} polígonos de água; {len(saida)} tocam os setores do mar")
    for f in saida:
        print("#", f["properties"]["nome"] or "(sem nome)", round(shape(f["geometry"]).intersection(mar).area * 1e4, 1), "x100 km² aprox")
    print("CSV_INICIO")
    print(json.dumps({"type": "FeatureCollection", "features": saida}))
    print("CSV_FIM")


if __name__ == "__main__":
    main()
