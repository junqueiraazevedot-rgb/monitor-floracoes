"""Gera data/zonas.geojson a partir dos contornos do OSM (simplificados).

Cada zona é recuada da margem (buffer negativo) para evitar mistura com terra,
fundo raso de borda e vegetação de margem.
"""
import json, pathlib, warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
from shapely.geometry import Polygon, box, mapping
from shapely.ops import transform
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parents[1]
src = json.load(open(ROOT / "data" / "contornos_osm.json"))
to_utm = Transformer.from_crs(4326, 31982, always_xy=True).transform   # SIRGAS 2000 / UTM 22S
to_geo = Transformer.from_crs(31982, 4326, always_xy=True).transform

def recua(poly, metros):
    p = transform(to_utm, poly).buffer(-metros)
    return transform(to_geo, p)

P = {k: Polygon(v).buffer(0) for k, v in src.items()}

zonas = []
def add(zid, area, nome, geom, tipo):
    geom = geom.buffer(0)
    if geom.is_empty: raise SystemExit(f"zona vazia: {zid}")
    zonas.append({"type": "Feature", "geometry": mapping(geom),
                  "properties": {"id": zid, "area": area, "nome": nome, "tipo": tipo,
                                 "km2": round(transform(to_utm, geom).area / 1e6, 2)}})

# Lagoa dos Esteves - cianobactéria
add("esteves", "Lagoa dos Esteves", "Lagoa dos Esteves", recua(P["esteves"], 60), "lagoa")

# Lagoa da Conceição - 3 setores
lc = P["conceicao"]
canal_box = box(-48.4700, -27.6095, -48.4600, -27.6000)
canal = lc.intersection(canal_box)
lc_in = recua(lc, 40)
dentro = lc_in.intersection(box(-48.50, -27.64, -48.4600, -27.6045)).difference(canal_box)
cima = lc_in.difference(canal_box).difference(dentro)
add("conceicao_cima", "Lagoa da Conceição", "Lagoa de Cima", cima, "lagoa")
add("conceicao_canal", "Lagoa da Conceição", "Canal / pontes (istmo)", canal, "lagoa")
add("conceicao_dentro", "Lagoa da Conceição", "Lagoa de Dentro", dentro, "lagoa")

# Baías - margem continental x lado da ilha
bn, bs = recua(P["norte"], 150), recua(P["sul"], 150)
add("baia_norte_oeste", "Baía Norte", "Baía Norte - lado continental", bn.intersection(box(-48.70, -27.70, -48.585, -27.40)), "baia")
add("baia_norte_leste", "Baía Norte", "Baía Norte - lado da ilha", bn.intersection(box(-48.585, -27.70, -48.45, -27.40)), "baia")
add("baia_sul_oeste", "Baía Sul", "Baía Sul - lado continental", bs.intersection(box(-48.70, -27.90, -48.595, -27.55)), "baia")
add("baia_sul_leste", "Baía Sul", "Baía Sul - lado da ilha", bs.intersection(box(-48.595, -27.90, -48.45, -27.55)), "baia")

for z in zonas:
    z["properties"]["sensor"] = "S2"
# preserva as zonas do mar (geradas a partir de data/costa_aproximada.json)
antigas = json.loads((ROOT / "data" / "zonas.geojson").read_text())["features"] if (ROOT / "data" / "zonas.geojson").exists() else []
zonas += [f for f in antigas if f["properties"].get("tipo") == "mar"]
out = {"type": "FeatureCollection", "features": zonas}
(ROOT / "data" / "zonas.geojson").write_text(json.dumps(out))
for z in zonas: print(f'{z["properties"]["id"]:20s} {z["properties"]["km2"]:7.2f} km²  {z["geometry"]["type"]}')
