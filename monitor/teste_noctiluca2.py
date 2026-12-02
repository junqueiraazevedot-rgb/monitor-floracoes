"""Experimento (só leitura): o que separa os pixels com NDNI corrigido > 0,20 da Noctiluca de jul/2024
dos pixels que também passam de 0,20 em outras situações (pluma de rio, fundo de 2023).
Para cada caso, histogramas de discriminadores calculados SÓ nos pixels com NDNI > 0,20.
Resultado no log entre CSV_INICIO/CSV_FIM. Uso: python -m monitor.teste_noctiluca2"""
import time

import requests
from shapely import transform as shp_transform
from shapely.geometry import mapping, shape

from . import config
from .sentinelhub import STATS_URL, UTM22S, Cliente, _para_utm

CASOS = [  # rótulo, zona, início, fim
    ("noctiluca_2024", "mar_sul", "2024-07-19", "2024-07-26"),
    ("noctiluca_2024", "mar_grande_floripa", "2024-07-21", "2024-07-25"),
    ("pluma_itajai", "mar_centro_norte", "2026-11-15", "2026-11-15"),
    ("pluma_itajai", "mar_centro_norte", "2026-11-30", "2026-11-30"),
    ("fundo_inv2023", "mar_sul", "2023-06-01", "2023-08-31"),
    ("fundo_ver2023", "mar_centro_norte", "2023-01-01", "2023-03-31"),
    ("fundo_ver2025", "mar_extremo_sul", "2025-01-01", "2025-03-31"),
]

# discriminadores (×100 ou ×1000 para bordas inteiras):
#  ndti   : 100*(R665-R560)/(R665+R560)  — turbidez (sedimento puxa para cima)
#  r510   : 100*R510/R560                — carotenoides da Noctiluca absorvem no azul-verde
#  nir    : 100*R865/R709                — sedimento mantém reflectância no infravermelho
#  tsm    : 100*TSM_NN (log10 g/m³)
#  ndni   : 100*NDNI                     — intensidade
SCRIPT = """//VERSION=3
function setup(){return{input:[{bands:["B04","B05","B06","B08","B11","B17","B21","T865","TSM_NN","dataMask"]}],
output:[{id:"ndti",bands:1,sampleType:"FLOAT32"},{id:"r510",bands:1,sampleType:"FLOAT32"},
{id:"nir",bands:1,sampleType:"FLOAT32"},{id:"tsm",bands:1,sampleType:"FLOAT32"},
{id:"ndni",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var ok = s.dataMask==1 && s.T865<0.4 && s.B21<0.02 && s.B04>0.0005;
 var ndni = (s.B11 - s.B04) / (s.B11 + s.B04);
 ok = ok && ndni > 0.20;
 return {ndti:[100*(s.B08-s.B06)/(s.B08+s.B06)], r510:[100*s.B05/s.B06], nir:[100*s.B17/Math.max(s.B11,1e-6)],
         tsm:[100*s.TSM_NN], ndni:[100*ndni], dataMask:[ok?1:0]};
}"""
HIST = {"ndti": (-100.0, 100.0, 40), "r510": (0.0, 200.0, 40), "nir": (0.0, 200.0, 40),
        "tsm": (-100.0, 200.0, 30), "ndni": (20.0, 100.0, 16)}


def main():
    cli = Cliente()
    zonas = {z["properties"]["id"]: z for z in config.zonas()}
    print("CSV_INICIO")
    print("caso,zona,indice,bin_ini,bin_fim,contagem")
    for rot, zid, ini, fim in CASOS:
        geom = mapping(shp_transform(shape(zonas[zid]["geometry"]), _para_utm))
        calc = {k: {"histograms": {"default": {"nBins": n, "lowEdge": lo, "highEdge": hi}}}
                for k, (lo, hi, n) in HIST.items()}
        body = {"input": {"bounds": {"geometry": geom, "properties": {"crs": UTM22S}},
                          "data": [{"type": "sentinel-3-olci-l2", "dataFilter": {"mosaickingOrder": "mostRecent"}}]},
                "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                                "aggregationInterval": {"of": "P1D"}, "evalscript": SCRIPT,
                                "resx": 300, "resy": 300},
                "calculations": calc}
        for t in range(5):
            r = requests.post(STATS_URL, json=body, timeout=300, headers={"Authorization": f"Bearer {cli.token()}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(20 * (t + 1)); continue
            break
        if r.status_code >= 400:
            print(f"# erro {rot} {zid}: {r.status_code} {r.text[:300]}"); continue
        soma = {}
        for item in r.json().get("data", []):
            for k, o in item.get("outputs", {}).items():
                for b in o["bands"]["B0"].get("histogram", {}).get("bins", []):
                    if b.get("count"):
                        chave = (k, b["lowEdge"], b["highEdge"])
                        soma[chave] = soma.get(chave, 0) + b["count"]
        for (k, lo, hi), n in sorted(soma.items()):
            print(f"{rot},{zid},{k},{lo},{hi},{n}")
    print("CSV_FIM")


if __name__ == "__main__":
    main()
