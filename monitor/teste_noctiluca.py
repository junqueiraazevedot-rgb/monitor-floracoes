"""Experimento (só leitura): histogramas de índices espectrais (OLCI nível 2, 300 m) nos setores do mar
durante a Noctiluca de 17–23/07/2024 e no mesmo período de 2023, para escolher um índice e um limiar
que separem a mancha do mar ao redor. Resultado no log entre CSV_INICIO/CSV_FIM.

Uso: python -m monitor.teste_noctiluca"""
import datetime as dt
import time

import requests
from shapely import transform as shp_transform
from shapely.geometry import mapping, shape

from . import config
from .sentinelhub import STATS_URL, UTM22S, Cliente, _para_utm

ZONAS = ["mar_sul", "mar_grande_floripa", "mar_centro_norte"]
PERIODOS = [("2024-07-15", "2024-07-24"), ("2023-07-15", "2023-07-24")]

# índices candidatos (Rrs corrigida):
#  r560_490 : verde/azul — Noctiluca (laranja/esverdeada) puxa o verde para cima
#  ndni     : (709-490)/(709+490) — análogo ao NDNI usado no artigo (Mafra et al. 2026)
#  r620_560 : alaranjado/verde
#  rmax     : reflectância máxima entre 560 e 709 (mancha muito brilhante)
SCRIPT = """//VERSION=3
function setup(){return{input:[{bands:["B04","B06","B07","B08","B11","B21","T865","dataMask"]}],
output:[{id:"r560_490",bands:1,sampleType:"FLOAT32"},{id:"ndni",bands:1,sampleType:"FLOAT32"},
{id:"r620_560",bands:1,sampleType:"FLOAT32"},{id:"rmax",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var ok = s.dataMask==1 && s.T865<0.4 && s.B21<0.02 && s.B04>0.0005;
 return {r560_490:[100*s.B06/s.B04], ndni:[100*(s.B11-s.B04)/(s.B11+s.B04)], r620_560:[100*s.B07/s.B06],
         rmax:[1000*Math.max(s.B06,s.B07,s.B08,s.B11)], dataMask:[ok?1:0]};
}"""
# valores escalados (×100 nas razões, ×1000 na reflectância) para bordas inteiras nos histogramas
HIST = {"r560_490": (0, 400, 40), "ndni": (-100, 100, 40), "r620_560": (0, 200, 40), "rmax": (0, 60, 30)}


def main():
    cli = Cliente()
    zonas = {z["properties"]["id"]: z for z in config.zonas()}
    print("CSV_INICIO")
    print("zona,data,indice,valid,bin_ini,bin_fim,contagem")
    for zid in ZONAS:
        geom = mapping(shp_transform(shape(zonas[zid]["geometry"]), _para_utm))
        for ini, fim in PERIODOS:
            calc = {k: {"histograms": {"default": {"nBins": n, "lowEdge": float(lo), "highEdge": float(hi)}}}
                    for k, (lo, hi, n) in HIST.items()}
            body = {"input": {"bounds": {"geometry": geom, "properties": {"crs": UTM22S}},
                              "data": [{"type": "sentinel-3-olci-l2", "dataFilter": {"mosaickingOrder": "mostRecent"}}]},
                    "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                                    "aggregationInterval": {"of": "P1D"}, "evalscript": SCRIPT, "resx": 300, "resy": 300},
                    "calculations": calc}
            for t in range(5):
                r = requests.post(STATS_URL, json=body, timeout=300,
                                  headers={"Authorization": f"Bearer {cli.token()}"})
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(20 * (t + 1)); continue
                break
            if r.status_code >= 400:
                print(f"# erro {zid} {ini}: {r.status_code} {r.text[:300]}"); continue
            for item in r.json().get("data", []):
                d = item["interval"]["from"][:10]
                for k, o in item.get("outputs", {}).items():
                    b = o["bands"]["B0"]
                    st = b.get("stats", {})
                    valid = st.get("sampleCount", 0) - st.get("noDataCount", 0)
                    if valid <= 0:
                        continue
                    for bin_ in b.get("histogram", {}).get("bins", []):
                        if bin_.get("count"):
                            print(f"{zid},{d},{k},{valid},{bin_['lowEdge']},{bin_['highEdge']},{bin_['count']}")
    print("CSV_FIM")


if __name__ == "__main__":
    main()
