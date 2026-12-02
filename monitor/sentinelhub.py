"""Coleta de estatísticas por zona no Copernicus Data Space (Sentinel Hub Statistical API)."""
import datetime as dt
import time

import numpy as np
import requests
from pyproj import Transformer
from shapely.geometry import shape, mapping
from shapely import transform as shp_transform

from . import config

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
class CotaEsgotada(RuntimeError):
    pass


STATS_URL = "https://sh.dataspace.copernicus.eu/api/v1/statistics"
UTM22S = "http://www.opengis.net/def/crs/EPSG/0/32722"

# Um único script calcula tudo o que o monitor usa. dataMask=1 só para pixel de água sem nuvem.
EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: [{bands: ["B02","B03","B04","B05","B08","B11","SCL","dataMask"]}],
    output: [
      {id: "ndci", bands: 1, sampleType: "FLOAT32"},
      {id: "b04",  bands: 1, sampleType: "FLOAT32"},
      {id: "fai",  bands: 1, sampleType: "FLOAT32"},
      {id: "dataMask", bands: 1}
    ]
  };
}
function evaluatePixel(s) {
  // SCL: 0 sem dado, 1 saturado, 3 sombra de nuvem, 8/9 nuvem, 10 cirrus, 11 neve
  var nuvem = [0,1,3,8,9,10,11].indexOf(s.SCL) >= 0;
  var ndwi = (s.B03 - s.B08) / (s.B03 + s.B08);
  var agua = (s.SCL == 6) || (ndwi > 0 && s.B11 < 0.06);
  var ok = s.dataMask == 1 && !nuvem && agua && s.B02 < 0.15;
  var ndci = (s.B05 - s.B04) / (s.B05 + s.B04);
  // índice de material flutuante (FAI adaptado ao Sentinel-2): NIR acima da linha vermelho-SWIR
  var fai = s.B08 - (s.B04 + (s.B11 - s.B04) * (842 - 665) / (1610 - 665));
  return {ndci: [ndci], b04: [s.B04], fai: [fai], dataMask: [ok ? 1 : 0]};
}
"""

# Sentinel-3 OLCI (300 m, diário) para o mar aberto. Reflectância de topo da atmosfera;
# como o alerta compara com o normal do próprio setor, o viés atmosférico médio se cancela.
#  B04=490  B06=560  B08=665  B10=681  B11=709  B12=754  B17=865  B21=1020 nm
EVALSCRIPT_S3 = """//VERSION=3
function setup() {
  return {
    input: [{bands: ["B04","B05","B06","B07","B08","B10","B11","B12","B17","B21","dataMask"]}],
    output: [
      {id: "mci",  bands: 1, sampleType: "FLOAT32"},
      {id: "ndni", bands: 1, sampleType: "FLOAT32"},
      {id: "r665", bands: 1, sampleType: "FLOAT32"},
      {id: "meso", bands: 1, sampleType: "FLOAT32"},
      {id: "trico", bands: 1, sampleType: "FLOAT32"},
      {id: "coco", bands: 1, sampleType: "FLOAT32"},
      {id: "dataMask", bands: 1}
    ]
  };
}
function evaluatePixel(s) {
  var ndwi = (s.B06 - s.B17) / (s.B06 + s.B17);
  var mci = s.B11 - s.B10 - (s.B12 - s.B10) * (708.75 - 681.25) / (753.75 - 681.25);
  var fai = s.B17 - (s.B08 + (s.B21 - s.B08) * (865 - 665) / (1020 - 665));
  var ndti = (s.B08 - s.B06) / (s.B08 + s.B06);           // turbidez (sedimento) 665 x 560
  var nuvem = s.B21 > 0.06 || s.B04 > 0.22;               // nuvem / reflexo forte
  // escuma de Trichodesmium: sobe o infravermelho, por isso não exige NDWI de água
  var escuma = !nuvem && s.B04 < 0.15 && (fai > 0.006 || mci > 0.004) && ndti < 0.05;
  var agua = ndwi > 0.1 || escuma;
  var ok = s.dataMask == 1 && agua && !nuvem;
  var ndni = (s.B11 - s.B04) / (s.B11 + s.B04);           // Noctiluca vermelha
  // água muito turva (sedimento de rio): não conta para clorofila nem Noctiluca
  var turva = ndti > -0.05;
  if (turva) { mci = -0.005; ndni = -1; }
  // Mesodinium (água vermelho-escura): vermelho acima do verde onde há biomassa
  var meso = mci > 0.001 ? (s.B07 - s.B06) / (s.B07 + s.B06) : -1;
  // cocolitoforídeo: água clara e brilhante no azul-verde, sem puxar para o vermelho (sedimento)
  var coco = (s.B05 > 0.10 && s.B08 / s.B05 < 0.5 && s.B21 < 0.04) ? 1 : 0;
  return {mci: [mci], ndni: [ndni], r665: [s.B08], meso: [meso],
          trico: [escuma ? 1 : 0], coco: [coco], dataMask: [ok ? 1 : 0]};
}
"""

_to_utm = Transformer.from_crs(4326, 32722, always_xy=True)


def _para_utm(xy):
    x, y = _to_utm.transform(xy[:, 0], xy[:, 1])
    return np.column_stack([x, y])


class Cliente:
    def __init__(self, client_id=None, client_secret=None):
        self.cid = client_id or config.CDSE_CLIENT_ID
        self.secret = client_secret or config.CDSE_CLIENT_SECRET
        self._token, self._exp = None, 0

    def token(self):
        if self._token and time.time() < self._exp - 60:
            return self._token
        r = requests.post(TOKEN_URL, data={"grant_type": "client_credentials",
                                           "client_id": self.cid, "client_secret": self.secret}, timeout=60)
        r.raise_for_status()
        j = r.json()
        self._token, self._exp = j["access_token"], time.time() + j.get("expires_in", 600)
        return self._token

    def estatisticas(self, geometria_wgs84, inicio: dt.date, fim: dt.date, sensor="S2", res_s3=300):
        """Retorna lista de dicts (uma linha por data com imagem) para a geometria."""
        geom = shp_transform(shape(geometria_wgs84), _para_utm)
        if sensor == "S3":
            dados = [{"type": "sentinel-3-olci", "dataFilter": {"mosaickingOrder": "mostRecent"}}]
            script, res, pct = EVALSCRIPT_S3, res_s3, [50, 90, 99]
        else:
            dados = [{"type": "sentinel-2-l2a",
                      "dataFilter": {"maxCloudCoverage": 90, "mosaickingOrder": "leastCC"}}]
            script, res, pct = EVALSCRIPT, 20, [10, 50, 90]
        body = {
            "input": {
                "bounds": {"geometry": mapping(geom), "properties": {"crs": UTM22S}},
                "data": dados,
            },
            "aggregation": {
                "timeRange": {"from": f"{inicio}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                "aggregationInterval": {"of": "P1D"},
                "evalscript": script,
                "resx": res, "resy": res,
            },
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": pct}}}}},
        }
        ultimo = ""
        for tentativa in range(4):
            try:
                r = requests.post(STATS_URL, json=body, timeout=300,
                                  headers={"Authorization": f"Bearer {self.token()}"})
            except requests.RequestException as e:
                ultimo = str(e); time.sleep(10 * (tentativa + 1)); continue
            if r.status_code == 429 or r.status_code >= 500:   # limite ou falha temporária do servidor
                ultimo = f"{r.status_code}: {r.text[:300]}"
                time.sleep(15 * (tentativa + 1))
                continue
            if r.status_code == 403 and "INSUFFICIENT" in r.text:
                raise CotaEsgotada("cota mensal do Copernicus esgotada (renova no dia 1º)")
            if r.status_code >= 400:
                raise RuntimeError(f"Statistical API {r.status_code}: {r.text[:500]}")
            return parse_resposta(r.json()) if sensor == "S2" else parse_resposta_s3(r.json(), res)
        # pedido grande demais para o servidor: divide o período ao meio e tenta de novo
        if (fim - inicio).days >= 8:
            meio = inicio + (fim - inicio) / 2
            return (self.estatisticas(geometria_wgs84, inicio, meio, sensor, res_s3)
                    + self.estatisticas(geometria_wgs84, meio + dt.timedelta(days=1), fim, sensor, res_s3))
        raise RuntimeError(f"Statistical API falhou em {inicio}..{fim}: {ultimo}")


def _stats(outputs, nome):
    try:
        return outputs[nome]["bands"]["B0"]["stats"]
    except KeyError:
        return None


def parse_resposta(j):
    linhas = []
    for item in j.get("data", []):
        if item.get("error"):
            continue
        data = item["interval"]["from"][:10]
        out = item.get("outputs", {})
        s_ndci, s_b04, s_fai = _stats(out, "ndci"), _stats(out, "b04"), _stats(out, "fai")
        if not s_ndci or not s_ndci.get("sampleCount"):
            continue
        n, nd = s_ndci["sampleCount"], s_ndci.get("noDataCount", 0)
        validos = n - nd
        if validos <= 0:
            continue
        p = s_ndci.get("percentiles", {})
        linhas.append({
            "data": data,
            "sensor": "S2",
            "n_pixels": n,
            "valid_frac": round(validos / n, 3),
            "ndci_mean": s_ndci.get("mean"),
            "ndci_p10": p.get("10.0"),
            "ndci_p50": p.get("50.0"),
            "ndci_p90": p.get("90.0"),
            "b04_p50": (s_b04 or {}).get("percentiles", {}).get("50.0"),
            "fai_p90": (s_fai or {}).get("percentiles", {}).get("90.0"),
        })
    return linhas


def parse_resposta_s3(j, res=300):
    PIXEL_KM2 = (res / 1000) ** 2
    linhas = []
    for item in j.get("data", []):
        if item.get("error"):
            continue
        out = item.get("outputs", {})
        mci, ndni, r665 = _stats(out, "mci"), _stats(out, "ndni"), _stats(out, "r665")
        meso, trico, coco = _stats(out, "meso"), _stats(out, "trico"), _stats(out, "coco")
        if not mci or not mci.get("sampleCount"):
            continue
        n, validos = mci["sampleCount"], mci["sampleCount"] - mci.get("noDataCount", 0)
        if validos <= 0:
            continue
        pm, pn, pr = mci.get("percentiles", {}), (ndni or {}).get("percentiles", {}), (r665 or {}).get("percentiles", {})
        linhas.append({
            "data": item["interval"]["from"][:10], "sensor": "S3", "n_pixels": n,
            "valid_frac": round(validos / n, 3),
            "mci_p50": pm.get("50.0"), "mci_p90": pm.get("90.0"), "mci_p99": pm.get("99.0"),
            "ndni_p90": pn.get("90.0"), "ndni_p99": pn.get("99.0"),
            "r665_p50": pr.get("50.0"),
            "meso_p99": ((meso or {}).get("percentiles") or {}).get("99.0"),
            # área (km²) com sinal: fração dos pixels válidos × pixels válidos × 0,09 km² (pixel de 300 m)
            "trico_km2": round((trico or {}).get("mean", 0) * validos * PIXEL_KM2, 2) if trico else None,
            "coco_km2": round((coco or {}).get("mean", 0) * validos * PIXEL_KM2, 2) if coco else None,
        })
    return linhas


# --- Extras do mar: OLCI nível 2 (reflectância corrigida) e SLSTR (temperatura) -------------------
# noct     : pixel com NDNI corrigido (709 x 490) > 0,20  (v2)
# noct3    : v2 + sem turbidez + pouco infravermelho + longe de borda de nuvem (v3; corta ~85% do ruído,
#            mantém 19 e 22/07/2024 no Sul de SC) — calibrado na Noctiluca de 19–23/07/2024
#            (2023, mesmo período: 0 a 1 km²; 2024: 6 a 15 km² no setor Sul de SC)
# adg443   : absorção por matéria orgânica dissolvida (log10 m⁻¹) — pluma da Lagoa dos Patos
# chlnn    : clorofila (rede neural, log10 mg/m³)
# sst      : temperatura de brilho em 11 µm (°C), p90 do setor (os pixels mais quentes = sem nuvem)
EVALSCRIPT_S3_L2 = """//VERSION=3
function setup(){return{input:[{bands:["B04","B06","B08","B11","B17","B21","T865","ADG443_NN","CHL_NN","dataMask"]}],
output:[{id:"noct",bands:1,sampleType:"FLOAT32"},{id:"noct3",bands:1,sampleType:"FLOAT32"},
{id:"adg",bands:1,sampleType:"FLOAT32"},{id:"chl",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){
 var ok = s.dataMask==1 && s.T865<0.4 && s.B21<0.02 && s.B04>0.0005;
 var ndni = (s.B11 - s.B04) / (s.B11 + s.B04);
 var ndti = (s.B08 - s.B06) / (s.B08 + s.B06);          // turbidez (sedimento puxa para cima)
 var nir = s.B17 / Math.max(s.B11, 1e-6);                // sedimento mantém reflectância em 865
 var v2 = ndni > 0.20;
 // v3: sem turbidez, pouco infravermelho e longe de borda de nuvem (aerossol baixo e azul não deprimido)
 // calibrado com jul/2024 (evento) x jul/2022, mar/2023, fev/2024, jun/2024 (bordas de nuvem)
 var v3 = v2 && ndti < -0.10 && nir < 0.15 && s.T865 < 0.14 && s.B04 > 0.0008;
 return {noct:[v2?1:0], noct3:[v3?1:0], adg:[s.ADG443_NN], chl:[s.CHL_NN], dataMask:[ok?1:0]};
}"""
EVALSCRIPT_SLSTR = """//VERSION=3
function setup(){return{input:[{bands:["S8","S9","dataMask"]}],
output:[{id:"sst",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]}}
function evaluatePixel(s){var ok=s.dataMask==1 && s.S8>283 && Math.abs(s.S8-s.S9)<3;
 return {sst:[s.S8-273.15],dataMask:[ok?1:0]};}"""


def _pedido(cli, geom_utm, inicio, fim, colecao, script, res, pct):
    body = {"input": {"bounds": {"geometry": mapping(geom_utm), "properties": {"crs": UTM22S}},
                      "data": [{"type": colecao, "dataFilter": {"mosaickingOrder": "mostRecent"}}]},
            "aggregation": {"timeRange": {"from": f"{inicio}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                            "aggregationInterval": {"of": "P1D"}, "evalscript": script, "resx": res, "resy": res},
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": pct}}}}}}
    for t in range(4):
        try:
            r = requests.post(STATS_URL, json=body, timeout=300, headers={"Authorization": f"Bearer {cli.token()}"})
        except requests.RequestException:
            time.sleep(10 * (t + 1)); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(15 * (t + 1)); continue
        if r.status_code == 403 and "INSUFFICIENT" in r.text:
            raise CotaEsgotada("cota mensal do Copernicus esgotada (renova no dia 1º)")
        if r.status_code >= 400:
            raise RuntimeError(f"Statistical API {colecao} {r.status_code}: {r.text[:300]}")
        return r.json().get("data", [])
    raise RuntimeError(f"Statistical API {colecao} falhou em {inicio}..{fim}")


def extras_mar(cli, geometria_wgs84, inicio, fim, res=300):
    """Linhas por data com noct_km2, adg443_p50, chlnn_p50 e sst_p90 (as que houver)."""
    geom = shp_transform(shape(geometria_wgs84), _para_utm)
    px_km2 = (res / 1000) ** 2
    por_data = {}
    for item in _pedido(cli, geom, inicio, fim, "sentinel-3-olci-l2", EVALSCRIPT_S3_L2, res, [50]):
        out = item.get("outputs", {})
        noct, adg, chl = _stats(out, "noct"), _stats(out, "adg"), _stats(out, "chl")
        noct3 = _stats(out, "noct3")
        if not noct or not noct.get("sampleCount"):
            continue
        validos = noct["sampleCount"] - noct.get("noDataCount", 0)
        if validos <= 0:
            continue
        d = item["interval"]["from"][:10]
        por_data.setdefault(d, {})["noct_km2"] = round(noct.get("mean", 0) * validos * px_km2, 2)
        if noct3 and noct3.get("sampleCount"):
            por_data[d]["noct3_km2"] = round(noct3.get("mean", 0) * validos * px_km2, 2)
        por_data[d]["adg443_p50"] = ((adg or {}).get("percentiles") or {}).get("50.0")
        por_data[d]["chlnn_p50"] = ((chl or {}).get("percentiles") or {}).get("50.0")
        por_data[d]["valid_frac_l2"] = round(validos / noct["sampleCount"], 3)
    for item in _pedido(cli, geom, inicio, fim, "sentinel-3-slstr", EVALSCRIPT_SLSTR, 1000, [90]):
        s = _stats(item.get("outputs", {}), "sst")
        if not s or s.get("sampleCount", 0) - s.get("noDataCount", 0) <= 0:
            continue
        d = item["interval"]["from"][:10]
        por_data.setdefault(d, {})["sst_p90"] = (s.get("percentiles") or {}).get("90.0")
    return [{"data": d, **v} for d, v in sorted(por_data.items())]
