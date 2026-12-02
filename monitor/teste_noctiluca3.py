"""Experimento (só leitura): compara, dia a dia, a área (km²) marcada como Noctiluca por
  v2  : NDNI corrigido > 0,20 (indicador atual, em teste)
  v3  : v2 + sem turbidez (NDTI 665/560 < -0,10) + pouco infravermelho (R865/R709 < 0,15)
  v3g : v3 calculado com pixel de 900 m (média dos pixels de 300 m): só manchas contínuas passam
nos meses em que o v2 mais acendeu e no evento de jul/2024. Uso: python -m monitor.teste_noctiluca3"""
import time

import requests
from shapely import transform as shp_transform
from shapely.geometry import mapping, shape

from . import config
from .sentinelhub import STATS_URL, UTM22S, Cliente, _para_utm

ZONAS = ["pr_norte", "pr_sul", "mar_norte", "mar_centro_norte", "mar_grande_floripa", "mar_sul", "mar_extremo_sul"]
PERIODOS = [("2022-07-01", "2022-07-31"), ("2023-03-01", "2023-03-31"), ("2024-02-01", "2024-02-29"),
            ("2024-06-01", "2024-06-30"), ("2024-07-15", "2024-07-31")]

SCRIPT = """//VERSION=3
function setup(){return{input:[{bands:["B04","B06","B08","B11","B17","B21","T865","dataMask"]}],
output:[{id:"v2",bands:1,sampleType:"FLOAT32"},{id:"v3",bands:1,sampleType:"FLOAT32"},
{id:"a",bands:1,sampleType:"FLOAT32"},{id:"b",bands:1,sampleType:"FLOAT32"},{id:"c",bands:1,sampleType:"FLOAT32"},
{id:"d",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var ok = s.dataMask==1 && s.T865<0.4 && s.B21<0.02 && s.B04>0.0005;
 var ndni = (s.B11 - s.B04) / (s.B11 + s.B04);
 var ndti = (s.B08 - s.B06) / (s.B08 + s.B06);
 var nir = s.B17 / Math.max(s.B11, 1e-6);
 var v2 = ndni > 0.20;
 var b = v2 && ndti < -0.10 && nir < 0.15;
 var v3 = b && s.T865 < 0.12 && s.B04 > 0.001;
 var a = b && s.T865 < 0.14 && s.B04 > 0.0008;
 var c = b && s.B04 > 0.001;
 var d = b && s.T865 < 0.12;
 return {v2:[v2?1:0], v3:[v3?1:0], a:[a?1:0], b:[b?1:0], c:[c?1:0], d:[d?1:0], dataMask:[ok?1:0]};
}"""


def pedir(cli, geom, ini, fim, res, reamostra):
    dados = {"type": "sentinel-3-olci-l2", "dataFilter": {"mosaickingOrder": "mostRecent"}}
    if reamostra:
        dados["processing"] = {"downsampling": "BILINEAR"}
    body = {"input": {"bounds": {"geometry": geom, "properties": {"crs": UTM22S}}, "data": [dados]},
            "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                            "aggregationInterval": {"of": "P1D"}, "evalscript": SCRIPT, "resx": res, "resy": res}}
    for t in range(5):
        r = requests.post(STATS_URL, json=body, timeout=300, headers={"Authorization": f"Bearer {cli.token()}"})
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(20 * (t + 1)); continue
        break
    if r.status_code >= 400:
        print(f"# erro {ini} {res}: {r.status_code} {r.text[:200]}")
        return {}
    out = {}
    for item in r.json().get("data", []):
        d = item["interval"]["from"][:10]
        for k, o in item.get("outputs", {}).items():
            st = o["bands"]["B0"]["stats"]
            val = st.get("sampleCount", 0) - st.get("noDataCount", 0)
            if val > 0:
                out[(d, k)] = (round(st.get("mean", 0) * val * (res / 1000) ** 2, 2), val)
    return out


def main():
    cli = Cliente()
    zonas = {z["properties"]["id"]: z for z in config.zonas()}
    print("CSV_INICIO")
    print("zona,data,v2_km2,v3_km2,a_km2,b_km2,c_km2,d_km2,validos300")
    for zid in ZONAS:
        geom = mapping(shp_transform(shape(zonas[zid]["geometry"]), _para_utm))
        for ini, fim in PERIODOS:
            a = pedir(cli, geom, ini, fim, 300, False)
            g = {}
            for d in sorted({k[0] for k in a}):
                vals = ",".join(str(a.get((d, k), ("", 0))[0]) for k in ("v2", "v3", "a", "b", "c", "d"))
                print(f"{zid},{d},{vals},{a.get((d, 'v2'), ('', 0))[1]}")
    print("CSV_FIM")


if __name__ == "__main__":
    main()
