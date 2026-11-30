"""Varredura exploratória (só leitura, não grava nada): litoral do Paraná.
Imprime estatísticas diárias em CSV no log. Uso: python -m monitor.varredura"""
import datetime as dt
import json
import time

import requests
from pyproj import Transformer
from shapely.geometry import LineString, mapping
from shapely.ops import transform

from .sentinelhub import Cliente, STATS_URL, UTM22S

# linha de costa aproximada do PR (sul -> norte), lon/lat
COSTA_PR = [(-48.60, -25.97), (-48.56, -25.88), (-48.53, -25.82), (-48.47, -25.72), (-48.38, -25.60),
            (-48.30, -25.56), (-48.25, -25.47), (-48.18, -25.38), (-48.08, -25.30), (-48.00, -25.22)]
PARA = Transformer.from_crs(4326, 32722, always_xy=True).transform
DE = Transformer.from_crs(32722, 4326, always_xy=True).transform


def faixa(pontos, d0, d1):
    """faixa no mar (lado leste/direito da linha) entre d0 e d1 metros da costa"""
    lin = transform(PARA, LineString(pontos))
    return lin.buffer(-d1, single_sided=True).difference(lin.buffer(-d0, single_sided=True).buffer(1))


SUL, NORTE = COSTA_PR[:5], COSTA_PR[4:]
AREAS = {
    "pr_sul_costa":   (faixa(SUL, 2000, 10000), ["S3", "S2"]),
    "pr_norte_costa": (faixa(NORTE, 2000, 10000), ["S3", "S2"]),
    "pr_sul_largo":   (faixa(SUL, 10000, 35000), ["S3"]),
    "pr_norte_largo": (faixa(NORTE, 10000, 35000), ["S3"]),
}

S3 = """//VERSION=3
function setup(){return{input:[{bands:["B04","B06","B08","B10","B11","B12","B17","B21","dataMask"]}],
output:[{id:"mci",bands:1,sampleType:"FLOAT32"},{id:"ndni",bands:1,sampleType:"FLOAT32"},
{id:"fai",bands:1,sampleType:"FLOAT32"},{id:"r665",bands:1,sampleType:"FLOAT32"},
{id:"f_fai",bands:1,sampleType:"FLOAT32"},{id:"f_mci",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var nuvem = s.B04 > 0.15;                       // nuvem: brilhante no azul (escuma não é)
 var ok = s.dataMask==1 && !nuvem;
 var mci = s.B11 - s.B10 - (s.B12 - s.B10)*(27.5/72.5);
 var ndni = (s.B11 - s.B04)/(s.B11 + s.B04);
 var fai = s.B17 - (s.B08 + (s.B21 - s.B08)*(865-665)/(1020-665));
 return {mci:[mci],ndni:[ndni],fai:[fai],r665:[s.B08],f_fai:[fai>0.01?1:0],f_mci:[mci>0.004?1:0],dataMask:[ok?1:0]};
}"""

S2 = """//VERSION=3
function setup(){return{input:[{bands:["B02","B04","B05","B08","B11","SCL","dataMask"]}],
output:[{id:"fai",bands:1,sampleType:"FLOAT32"},{id:"ndci",bands:1,sampleType:"FLOAT32"},
{id:"f_fai",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var nuvem = [3,8,9,10].indexOf(s.SCL) >= 0 || s.B02 > 0.15;
 var ok = s.dataMask==1 && !nuvem;
 var fai = s.B08 - (s.B04 + (s.B11 - s.B04)*(842-665)/(1610-665));
 var ndci = (s.B05 - s.B04)/(s.B05 + s.B04);
 return {fai:[fai],ndci:[ndci],f_fai:[fai>0.02?1:0],dataMask:[ok?1:0]};
}"""


def pedir(cli, geom, ini, fim, sensor):
    if sensor == "S3":
        dados = [{"type": "sentinel-3-olci", "dataFilter": {"mosaickingOrder": "mostRecent"}}]
        script, res = S3, 300
    else:
        dados = [{"type": "sentinel-2-l2a", "dataFilter": {"maxCloudCoverage": 80, "mosaickingOrder": "leastCC"}}]
        script, res = S2, 60
    body = {"input": {"bounds": {"geometry": mapping(geom), "properties": {"crs": UTM22S}}, "data": dados},
            "aggregation": {"timeRange": {"from": f"{ini}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                            "aggregationInterval": {"of": "P1D"}, "evalscript": script, "resx": res, "resy": res},
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": [50, 90, 99]}}}}}}
    for t in range(5):
        r = requests.post(STATS_URL, json=body, timeout=300, headers={"Authorization": f"Bearer {cli.token()}"})
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(15 * (t + 1)); continue
        r.raise_for_status()
        return r.json().get("data", [])
    print(f"# falhou {sensor} {ini}..{fim}")
    return []


def main():
    cli = Cliente()
    hoje = dt.date.today()
    periodos = [(dt.date(hoje.year, 10, 15), hoje)]
    for y in range(2022, hoje.year):
        periodos.append((dt.date(y, 10, 15), dt.date(y, 12, 15)))
    print("GEO_INICIO")
    print(json.dumps({k: mapping(transform(DE, g)) for k, (g, _) in AREAS.items()}))
    print("GEO_FIM")
    print("CSV_INICIO")
    print("area,sensor,data,valid_frac,metrica,p50,p90,p99,media")
    for nome, (geom, sensores) in AREAS.items():
        for sensor in sensores:
            for ini, fim in periodos:
                a = ini
                while a <= fim:
                    b = min(fim, a + dt.timedelta(days=20))
                    for item in pedir(cli, geom, a, b, sensor):
                        out = item.get("outputs", {})
                        d = item["interval"]["from"][:10]
                        for met, o in out.items():
                            st = o["bands"]["B0"]["stats"]
                            n = st.get("sampleCount", 0); nd = st.get("noDataCount", 0)
                            if not n or n == nd:
                                continue
                            p = st.get("percentiles", {})
                            print(f"{nome},{sensor},{d},{(n - nd) / n:.3f},{met},{p.get('50.0')},{p.get('90.0')},{p.get('99.0')},{st.get('mean')}")
                    a = b + dt.timedelta(days=1)
    print("CSV_FIM")


if __name__ == "__main__":
    main()
