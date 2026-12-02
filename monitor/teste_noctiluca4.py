"""Experimento (só leitura): pixels da v3 no evento de 2024 x bordas de nuvem de 2022.
Antes: o que separa os pixels com NDNI corrigido > 0,20 da Noctiluca de jul/2024
dos pixels que também passam de 0,20 em outras situações (pluma de rio, fundo de 2023).
Para cada caso, histogramas de discriminadores calculados SÓ nos pixels com NDNI > 0,20.
Resultado no log entre CSV_INICIO/CSV_FIM. Uso: python -m monitor.teste_noctiluca2"""
import time

import requests
from shapely import transform as shp_transform
from shapely.geometry import mapping, shape

from . import config
from .sentinelhub import STATS_URL, UTM22S, Cliente, _para_utm

CASOS = [  # rótulo, zona, início, fim  (só pixels que passam na v3)
    ("evento_2024", "mar_sul", "2024-07-19", "2024-07-19"), ("evento_2024", "mar_sul", "2024-07-22", "2024-07-23"),
    ("evento_2024", "mar_sul", "2024-07-26", "2024-07-26"), ("evento_2024", "mar_norte", "2024-07-26", "2024-07-26"),
    ("evento_2024", "mar_centro_norte", "2024-07-26", "2024-07-26"),
    ("borda_2022", "mar_extremo_sul", "2022-07-22", "2022-07-24"), ("borda_2022", "mar_grande_floripa", "2022-07-24", "2022-07-24"),
    ("borda_2022", "mar_grande_floripa", "2022-07-28", "2022-07-28"), ("borda_2022", "mar_sul", "2022-07-28", "2022-07-28"),
    ("borda_2022", "mar_norte", "2022-07-06", "2022-07-06"),
]

# discriminadores (×100 ou ×1000 para bordas inteiras):
#  ndti   : 100*(R665-R560)/(R665+R560)  — turbidez (sedimento puxa para cima)
#  r510   : 100*R510/R560                — carotenoides da Noctiluca absorvem no azul-verde
#  nir    : 100*R865/R709                — sedimento mantém reflectância no infravermelho
#  tsm    : 100*TSM_NN (log10 g/m³)
#  ndni   : 100*NDNI                     — intensidade
SCRIPT = """//VERSION=3
function setup(){return{input:[{bands:["B04","B05","B06","B08","B11","B17","B21","T865","dataMask"]}],
output:[{id:"t865",bands:1,sampleType:"FLOAT32"},{id:"b21",bands:1,sampleType:"FLOAT32"},
{id:"b17",bands:1,sampleType:"FLOAT32"},{id:"b11",bands:1,sampleType:"FLOAT32"},
{id:"b04",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var ok = s.dataMask==1 && s.T865<0.4 && s.B21<0.02 && s.B04>0.0005;
 var ndni = (s.B11 - s.B04) / (s.B11 + s.B04);
 var ndti = (s.B08 - s.B06) / (s.B08 + s.B06);
 var nir = s.B17 / Math.max(s.B11, 1e-6);
 ok = ok && ndni > 0.20 && ndti < -0.10 && nir < 0.15;
 return {t865:[1000*s.T865], b21:[10000*s.B21], b17:[10000*s.B17], b11:[10000*s.B11], b04:[10000*s.B04], dataMask:[ok?1:0]};
}"""
HIST = {"t865": (0.0, 400.0, 40), "b21": (0.0, 200.0, 40), "b17": (0.0, 200.0, 40),
        "b11": (0.0, 400.0, 40), "b04": (0.0, 400.0, 40)}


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
