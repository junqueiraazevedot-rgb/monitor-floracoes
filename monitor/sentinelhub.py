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

    def estatisticas(self, geometria_wgs84, inicio: dt.date, fim: dt.date, max_nuvem=90):
        """Retorna lista de dicts (uma linha por data com imagem) para a geometria."""
        geom = shp_transform(shape(geometria_wgs84), _para_utm)
        body = {
            "input": {
                "bounds": {"geometry": mapping(geom), "properties": {"crs": UTM22S}},
                "data": [{"type": "sentinel-2-l2a",
                          "dataFilter": {"maxCloudCoverage": max_nuvem, "mosaickingOrder": "leastCC"}}],
            },
            "aggregation": {
                "timeRange": {"from": f"{inicio}T00:00:00Z", "to": f"{fim}T23:59:59Z"},
                "aggregationInterval": {"of": "P1D"},
                "evalscript": EVALSCRIPT,
                "resx": 20, "resy": 20,
            },
            "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": [10, 50, 90]}}}}},
        }
        for tentativa in range(4):
            r = requests.post(STATS_URL, json=body, timeout=300,
                              headers={"Authorization": f"Bearer {self.token()}"})
            if r.status_code == 429:
                time.sleep(15 * (tentativa + 1))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Statistical API {r.status_code}: {r.text[:500]}")
            return parse_resposta(r.json())
        raise RuntimeError("Statistical API: limite de requisições excedido")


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
