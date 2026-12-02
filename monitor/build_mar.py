"""Gera os setores do mar (Sentinel-3) para PR + SC e substitui os antigos em data/zonas.geojson.
Faixa de 3 a 50 km da costa (linha de costa aproximada), cortada por trechos da costa."""
import json, pathlib
from shapely.geometry import LineString, mapping
from shapely.ops import transform
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parents[1]
PARA = Transformer.from_crs(4326, 32722, always_xy=True).transform
DE = Transformer.from_crs(32722, 4326, always_xy=True).transform

# costa do PR de norte para sul (Ararapira -> Barra do Saí) + costa de SC (já de norte para sul)
PR = [(-48.00, -25.22), (-48.08, -25.30), (-48.18, -25.38), (-48.25, -25.47), (-48.30, -25.56),
      (-48.38, -25.60), (-48.47, -25.72), (-48.53, -25.82), (-48.56, -25.88)]
SC = [tuple(p) for p in json.load(open(ROOT / "data" / "costa_aproximada.json"))]
COSTA = PR + SC
D0, D1 = 3000, 50000

SETORES = [  # id, área, nome, lat inicial (norte), lat final (sul)
    ("pr_norte", "Litoral do PR (mar)", "PR norte (Ararapira–Pontal do Sul)", -25.22, -25.60),
    ("pr_sul", "Litoral do PR (mar)", "PR sul (Pontal do Sul–Guaratuba)", -25.60, -25.97),
    ("mar_norte", "Litoral de SC (mar)", "Norte (Itapoá–Barra Velha)", -25.97, -26.63),
    ("mar_centro_norte", "Litoral de SC (mar)", "Centro-norte (Barra Velha–Ganchos)", -26.63, -27.30),
    ("mar_grande_floripa", "Litoral de SC (mar)", "Grande Florianópolis (Ganchos–Pinheira)", -27.30, -27.92),
    ("mar_sul", "Litoral de SC (mar)", "Sul (Pinheira–Laguna)", -27.92, -28.48),
    ("mar_extremo_sul", "Litoral de SC (mar)", "Extremo sul (Laguna–Passo de Torres)", -28.48, -29.33),
]


def trecho(lat_n, lat_s):
    pts = [p for p in COSTA if lat_s - 1e-9 <= p[1] <= lat_n + 1e-9]
    return transform(PARA, LineString(pts))


def faixa(lin):
    # costa de norte para sul: o mar fica à esquerda -> buffer positivo de um lado
    return lin.buffer(D1, single_sided=True).difference(lin.buffer(D0, single_sided=True).buffer(1))


def agua_interior_utm():
    """Lagunas e lagos (OSM) que caem dentro da faixa do mar: saem dos setores."""
    arq = ROOT / "data" / "agua_interior.geojson"
    if not arq.exists():
        return None
    from shapely.geometry import shape as _shape
    from shapely.ops import unary_union
    return unary_union([transform(PARA, _shape(f["geometry"])).buffer(300)
                        for f in json.load(open(arq))["features"]])


def main():
    gj = json.load(open(ROOT / "data" / "zonas.geojson"))
    lagunas = agua_interior_utm()
    outras = [f for f in gj["features"] if f["properties"].get("tipo") != "mar"]
    novas, usado = [], None
    for zid, area, nome, ln, ls in SETORES:
        g = faixa(trecho(ln, ls))
        if usado is not None:
            g = g.difference(usado)          # sem sobreposição entre setores vizinhos
        usado = g if usado is None else usado.union(g)
        if lagunas is not None:
            g = g.difference(lagunas)        # tira lagunas costeiras (Santa Marta, Camacho, Garopaba do Sul...)
        g = g.buffer(0).simplify(200)
        novas.append({"type": "Feature", "geometry": mapping(transform(DE, g)),
                      "properties": {"id": zid, "area": area, "nome": nome, "tipo": "mar", "sensor": "S3",
                                     "km2": round(g.area / 1e6)}})
        c = g.centroid
        print(zid, round(g.area / 1e6), "km²", [round(v, 2) for v in transform(DE, c).coords[0]])
    gj["features"] = outras + novas
    json.dump(gj, open(ROOT / "data" / "zonas.geojson", "w"))


if __name__ == "__main__":
    main()
