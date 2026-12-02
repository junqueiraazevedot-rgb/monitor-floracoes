"""Extração experimental (não grava no Supabase): espectro completo corrigido (OLCI nível 2),
produtos de água (clorofila, sólidos, matéria orgânica dissolvida, Kd490) e temperatura de brilho
(SLSTR 11 µm, aproximação da temperatura da superfície) por setor do mar e por dia.
Saída: CSV em saida/espectro.csv (o workflow guarda como artefato).

Uso: python -m monitor.espectro 2024-04-01 2024-10-31 [2023-04-01 2023-10-31 ...] [--zonas a,b] [--res 600]
"""
import argparse
import csv
import datetime as dt
import os
import time

import requests
from shapely import transform as shp_transform
from shapely.geometry import mapping, shape

from . import config
from .sentinelhub import STATS_URL, UTM22S, Cliente, CotaEsgotada, _para_utm

BANDAS = ["B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B09", "B10", "B11", "B12",
          "B16", "B17", "B18", "B21"]
# comprimentos de onda (nm) do OLCI, para referência na análise
NM = {"B01": 400, "B02": 412.5, "B03": 442.5, "B04": 490, "B05": 510, "B06": 560, "B07": 620,
      "B08": 665, "B09": 673.75, "B10": 681.25, "B11": 708.75, "B12": 753.75, "B16": 778.75,
      "B17": 865, "B18": 885, "B21": 1020}
PRODUTOS = ["CHL_NN", "CHL_OC4ME", "TSM_NN", "ADG443_NN", "KD490_M07", "T865"]

ES_OLCI = "//VERSION=3\nfunction setup(){return{input:[{bands:%s}],output:[%s,{id:\"dataMask\",bands:1}]}}\n" \
          "function evaluatePixel(s){\n" \
          " var ok = s.dataMask==1 && s.T865 < 0.4 && s.B21 < 0.02 && s.B04 > 0;  // nuvem, aerossol alto, reflexo\n" \
          " return {%s, dataMask:[ok?1:0]};\n}"
ES_SLSTR = ("//VERSION=3\nfunction setup(){return{input:[{bands:[\"S8\",\"S9\",\"dataMask\"]}],"
            "output:[{id:\"bt11\",bands:1,sampleType:\"FLOAT32\"},{id:\"dataMask\",bands:1}]}}\n"
            "function evaluatePixel(s){var ok=s.dataMask==1 && s.S8>283 && Math.abs(s.S8-s.S9)<3;"
            "return{bt11:[s.S8-273.15],dataMask:[ok?1:0]};}")


def script_olci():
    todas = BANDAS + PRODUTOS
    saidas = ",".join(f'{{id:"{b}",bands:1,sampleType:"FLOAT32"}}' for b in todas)
    rets = ",".join(f"{b}:[s.{b}]" for b in todas)
    import json
    return ES_OLCI % (json.dumps(todas + ["dataMask"]), saidas, rets)


def pedir(cli, geom, ini, fim, colecao, script, res):
    body = {"input": {"bounds": {"geometry": geom, "properties": {"crs": UTM22S}},
                      "data": [{"type": colecao, "dataFilter": {"mosaickingOrder": "mostRecent"}}]},
            "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                            "aggregationInterval": {"of": "P1D"}, "evalscript": script, "resx": res, "resy": res},
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": [10, 50, 90]}}}}}}
    for t in range(6):
        r = requests.post(STATS_URL, json=body, timeout=300, headers={"Authorization": f"Bearer {cli.token()}"})
        if r.status_code == 403 and "INSUFFICIENT" in r.text:
            raise CotaEsgotada("cota mensal esgotada")
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(20 * (t + 1)); continue
        if r.status_code >= 400:
            print(f"# erro {colecao} {ini}..{fim}: {r.status_code} {r.text[:300]}")
            return []
        return r.json().get("data", [])
    print(f"# falhou {colecao} {ini}..{fim}")
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("datas", nargs="+", help="pares início fim")
    ap.add_argument("--zonas", default="")
    ap.add_argument("--res", type=int, default=600)
    a = ap.parse_args()
    pares = list(zip(a.datas[0::2], a.datas[1::2]))
    alvo = [z for z in a.zonas.split(",") if z]
    zonas = [z for z in config.zonas() if z["properties"]["tipo"] == "mar"
             and (not alvo or z["properties"]["id"] in alvo)]
    cli = Cliente()
    os.makedirs("saida", exist_ok=True)
    so = script_olci()
    with open("saida/espectro.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["zona", "data", "fonte", "variavel", "valid_frac", "p10", "p50", "p90", "media"])
        for z in zonas:
            zid = z["properties"]["id"]
            geom = mapping(shp_transform(shape(z["geometry"]), _para_utm))
            for ini, fim in pares:
                a0, f0 = dt.date.fromisoformat(ini), dt.date.fromisoformat(fim)
                while a0 <= f0:
                    b0 = min(f0, a0 + dt.timedelta(days=30))
                    try:
                        for col, scr, nome in (("sentinel-3-olci-l2", so, "OLCI_L2"),
                                               ("sentinel-3-slstr", ES_SLSTR, "SLSTR")):
                            n = 0
                            for item in pedir(cli, geom, a0, b0, col, scr, a.res if nome == "OLCI_L2" else 1000):
                                d = item["interval"]["from"][:10]
                                for var, o in item.get("outputs", {}).items():
                                    st = o["bands"]["B0"]["stats"]
                                    tot, nd = st.get("sampleCount", 0), st.get("noDataCount", 0)
                                    if not tot or tot == nd:
                                        continue
                                    p = st.get("percentiles", {})
                                    w.writerow([zid, d, nome, var, round((tot - nd) / tot, 3),
                                                p.get("10.0"), p.get("50.0"), p.get("90.0"), st.get("mean")])
                                n += 1
                            print(f"{zid} {nome} {a0}..{b0}: {n} dias")
                    except CotaEsgotada as e:
                        print("PARANDO:", e); return
                    f.flush()
                    a0 = b0 + dt.timedelta(days=1)


def imprime():
    # o artefato do GitHub não é acessível de fora; o CSV vai também para o log
    if os.path.exists("saida/espectro.csv"):
        print("CSV_INICIO")
        print(open("saida/espectro.csv").read().strip())
        print("CSV_FIM")


if __name__ == "__main__":
    try:
        main()
    finally:
        imprime()
