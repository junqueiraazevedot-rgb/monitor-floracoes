"""Sondagem (só leitura, gasto mínimo de cota): quais coleções e bandas do Sentinel-3
estão disponíveis no Sentinel Hub do Copernicus. Uso: python -m monitor.sondagem"""
import json

import requests

from shapely.geometry import shape, mapping
from shapely import transform as shp_transform
from .sentinelhub import Cliente, STATS_URL, UTM22S, _para_utm

CATALOGO = "https://sh.dataspace.copernicus.eu/api/v1/catalog/1.0.0/collections"
# quadradinho de ~6 x 6 km no mar, ao largo de Garopaba (Noctiluca de 19/07/2024)
AREA = {"type": "Polygon", "coordinates": [[[-48.55, -28.05], [-48.49, -28.05], [-48.49, -28.0],
                                            [-48.55, -28.0], [-48.55, -28.05]]]}

CANDIDATAS = {
    "sentinel-3-olci-l2": [
        ["B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B09", "B10", "B11", "B12",
         "B16", "B17", "B18", "B21"],
        ["CHL_OC4ME"], ["CHL_NN"], ["TSM_NN"], ["ADG443_NN"], ["KD490_M07"], ["T865"], ["PAR"],
        ["WQSF"], ["WQSF_lsb"], ["WQSF_msb"],
    ],
    "sentinel-3-slstr": [["S7"], ["S8"], ["S1", "S2", "S3"]],
    "sentinel-3-slstr-l2": [["SST"], ["sea_surface_temperature"], ["dataMask"]],
}


def testa(cli, colecao, bandas, dia="2024-07-18"):
    ini = "2024-07-17" if dia == "2024-07-18" else dia
    saidas = ",".join(f'{{id:"{b}",bands:1,sampleType:"FLOAT32"}}' for b in bandas)
    rets = ",".join(f"{b}:[s.{b}]" for b in bandas)
    script = (f'//VERSION=3\nfunction setup(){{return{{input:[{{bands:{json.dumps(bandas + ["dataMask"])}}}],'
              f'output:[{saidas},{{id:"dataMask",bands:1}}]}}}}\n'
              f'function evaluatePixel(s){{return{{{rets},dataMask:[s.dataMask]}}}}')
    geom = mapping(shp_transform(shape(AREA), _para_utm))
    body = {"input": {"bounds": {"geometry": geom, "properties": {"crs": UTM22S}}, "data": [{"type": colecao, "dataFilter": {"mosaickingOrder": "mostRecent"}}]},
            "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{dia}T23:59:59Z"},
                            "aggregationInterval": {"of": "P1D"}, "evalscript": script,
                            "resx": 300, "resy": 300},
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": [50]}}}}}}
    r = requests.post(STATS_URL, json=body, timeout=120, headers={"Authorization": f"Bearer {cli.token()}"})
    if r.status_code >= 400:
        return f"ERRO {r.status_code}: {r.text[:300]}"
    j = r.json()
    if not j.get("data"):
        return "VAZIO: " + json.dumps(j)[:400]
    out = {}
    for item in r.json().get("data", []):
        for k, v in item.get("outputs", {}).items():
            st = v["bands"]["B0"]["stats"]
            out[k] = (round(st["mean"], 5) if isinstance(st.get("mean"), (int, float)) else st.get("mean"), st.get("sampleCount"), st.get("noDataCount"))
    return out or "sem dados nesse dia"


def main():
    cli = Cliente()
    r = requests.get(CATALOGO, headers={"Authorization": f"Bearer {cli.token()}"}, timeout=60)
    ids = [c.get("id") for c in r.json().get("collections", [])] if r.ok else [f"ERRO {r.status_code}"]
    print("COLECOES:", ids)
    import datetime as dt
    d = dt.date(2024, 7, 19)
    print("CONTROLE L1 (caminho do sistema):", cli.estatisticas(AREA, d - dt.timedelta(days=2), d, "S3")[:3])
    print("CONTROLE L1 (caminho da sondagem):", testa(cli, "sentinel-3-olci", ["B08"], "2024-07-19"))
    for col, grupos in CANDIDATAS.items():
        for bandas in grupos:
            print(col, bandas, "->", testa(cli, col, bandas))
    # janela de 5 dias para garantir passagem
    print("JANELA", testa(cli, "sentinel-3-olci-l2", ["B08", "CHL_NN"], "2024-07-19"))


if __name__ == "__main__":
    main()
