"""Experimento (só leitura): Karenia nas baías com o Sentinel-3 OLCI (L2 WFR, Planetary Computer).

Método de Amin et al. (2009) para Karenia brevis, adaptado à reflectância do OLCI:
  RBD  = R681 - R665                    (fluorescência: clorofila viva; sedimento não emite)
  KBBI = (R681 - R665) / (R681 + R665)  (alto quando há fluorescência e pouco espalhamento)
  FLH  = R681 - linha de base 665-709
Mais o brilho em 560 nm (espalhamento) e o CHL_NN do próprio produto.
Lê só a janela das baías de cada arquivo NetCDF (leitura parcial por HTTP).

Saída: CSV no log entre CSV_INICIO e CSV_FIM. Uso: python -m monitor.teste_karenia_olci
Período: variável KAR_PERIODO="AAAA-MM-DD/AAAA-MM-DD" (padrão 2019-01-01/hoje).
"""
import concurrent.futures as cf
import datetime as dt
import json
import os
import sys
import time

import fsspec
import numpy as np
import planetary_computer
import pystac_client
import xarray as xr
from shapely import contains_xy
from shapely.geometry import shape
from shapely.ops import unary_union

PERIODO = os.environ.get("KAR_PERIODO") or f"2019-01-01/{dt.date.today().isoformat()}"
BAIAS = {"baia_norte": ["baia_norte_oeste", "baia_norte_leste"],
         "baia_sul": ["baia_sul_oeste", "baia_sul_leste"]}
BANDAS = {"r443": "Oa03", "r490": "Oa04", "r560": "Oa06", "r665": "Oa08", "r681": "Oa10", "r709": "Oa11"}
RUINS = {"INVALID", "LAND", "CLOUD", "CLOUD_AMBIGUOUS", "CLOUD_MARGIN", "SNOW_ICE", "HIGHGLINT",
         "COSMETIC", "SUSPECT", "SATURATED", "AC_FAIL", "WHITECAPS", "OCNN_FAIL"}
EVENTOS = [("2024-03-01", "2024-04-10"), ("2026-03-25", "2026-05-10")]


def zonas():
    j = json.load(open("data/zonas.geojson"))
    geo = {f["properties"]["id"]: shape(f["geometry"]) for f in j["features"]}
    return {b: unary_union([geo[z] for z in ids]) for b, ids in BAIAS.items()}


def abrir(href):
    return xr.open_dataset(fsspec.open(href, block_size=2 ** 20).open(), engine="h5netcdf",
                           mask_and_scale=True, decode_times=False)


def processa(item, zs, caixa):
    it = planetary_computer.sign(item)
    a = it.assets
    tie = abrir(a["tie-geo-coordinates"].href)
    tl, tn = tie["latitude"].values, tie["longitude"].values
    ac = int(tie.attrs.get("ac_subsampling_factor", 64))
    al = int(tie.attrs.get("al_subsampling_factor", 64))
    minx, miny, maxx, maxy = caixa
    dentro = (tn > minx - 0.3) & (tn < maxx + 0.3) & (tl > miny - 0.3) & (tl < maxy + 0.3)
    if not dentro.any():
        return []
    rr, cc = np.nonzero(dentro)
    r0, r1 = max(rr.min() * al - al, 0), (rr.max() + 2) * al
    c0, c1 = max(cc.min() * ac - ac, 0), (cc.max() + 2) * ac
    geo = abrir(a["geo-coordinates"].href).isel(rows=slice(r0, r1), columns=slice(c0, c1))
    lat, lon = geo["latitude"].values, geo["longitude"].values
    na_caixa = (lon > minx) & (lon < maxx) & (lat > miny) & (lat < maxy)
    if na_caixa.sum() < 50:
        return []
    ys, xs = np.nonzero(na_caixa)
    sl = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    lat, lon = lat[sl], lon[sl]
    R0, C0 = r0 + sl[0].start, c0 + sl[1].start
    jan = dict(rows=slice(R0, R0 + lat.shape[0]), columns=slice(C0, C0 + lat.shape[1]))

    wq = abrir(a["wqsf"].href)
    var = wq["WQSF"]
    masks = [int(m) for m in np.atleast_1d(var.attrs["flag_masks"])]
    nomes = str(var.attrs["flag_meanings"]).split()
    flags = var.isel(**jan).values.astype("uint64")
    ruim = np.zeros(flags.shape, bool)
    for m, n in zip(masks, nomes):
        if n in RUINS:
            ruim |= (flags & np.uint64(m)) > 0
    bd = {}
    for k, b in BANDAS.items():
        bd[k] = abrir(a[f"{b.lower()}-reflectance"].href)[f"{b}_reflectance"].isel(**jan).values.astype("float32")
    chl = abrir(a["chl-nn"].href)["CHL_NN"].isel(**jan).values.astype("float32")
    ok = ~ruim
    for v in bd.values():
        ok &= np.isfinite(v)
    rbd = bd["r681"] - bd["r665"]
    kbbi = rbd / (bd["r681"] + bd["r665"])
    flh = bd["r681"] - (bd["r665"] + (bd["r709"] - bd["r665"]) * (681 - 665) / (709 - 665))
    saida = []
    for bn, g in zs.items():
        dentro = contains_xy(g, lon, lat)
        tot = int(dentro.sum())
        v = dentro & ok
        n = int(v.sum())
        if tot == 0 or n < max(20, 0.3 * tot):
            continue
        q = lambda x, p: round(float(np.nanpercentile(x[v], p)), 5)  # noqa: E731
        saida.append({
            "data": it.datetime.strftime("%Y-%m-%d %H:%M"), "baia": bn, "n": n, "valid_frac": round(n / tot, 3),
            "rbd_p50": q(rbd, 50), "rbd_p90": q(rbd, 90), "kbbi_p50": q(kbbi, 50), "kbbi_p90": q(kbbi, 90),
            "flh_p50": q(flh, 50), "flh_p90": q(flh, 90), "r560_p50": q(bd["r560"], 50),
            "r443_r560": round(float(np.nanmedian(bd["r443"][v] / bd["r560"][v])), 4),
            "chlnn_p50": round(float(np.nanpercentile(10 ** chl[v], 50)), 3) if np.isfinite(chl[v]).any() else "",
            "frac_rbd_001": round(float((rbd[v] > 0.001).mean()), 3),
            "frac_rbd_002": round(float((rbd[v] > 0.002).mean()), 3),
            "frac_kbbi_01": round(float((kbbi[v] > 0.1).mean()), 3),
        })
    return saida


def main():
    zs = zonas()
    caixa = unary_union(list(zs.values())).bounds
    cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
    itens = list(cat.search(collections=["sentinel-3-olci-wfr-l2-netcdf"], bbox=caixa, datetime=PERIODO,
                            query={"eo:cloud_cover": {"lt": 85}}).items())
    print(f"{len(itens)} cenas OLCI em {PERIODO}", flush=True)
    reg, erros = [], 0
    with cf.ThreadPoolExecutor(16) as ex:
        fut = {ex.submit(processa, it, zs, caixa): it for it in itens}
        for k, f in enumerate(cf.as_completed(fut)):
            try:
                reg += f.result()
            except Exception as e:  # noqa: BLE001
                erros += 1
                if erros <= 10:
                    print(f"{fut[f].id}: erro {type(e).__name__} {e}", file=sys.stderr)
            if k % 100 == 0:
                print(f"{k}/{len(itens)}", flush=True)
    print(f"{len(reg)} registros, {erros} erros")
    reg.sort(key=lambda r: (r["data"], r["baia"]))
    cols = list(reg[0].keys()) if reg else []
    print("CSV_INICIO")
    print(",".join(cols))
    for r in reg:
        print(",".join(str(r[c]) for c in cols))
    print("CSV_FIM")

    def no_evento(d):
        return any(a <= d[:10] <= b for a, b in EVENTOS)
    for bn in BAIAS:
        rr = [r for r in reg if r["baia"] == bn and r["valid_frac"] >= 0.5]
        if not rr:
            continue
        for chave in ["rbd_p90", "flh_p90", "kbbi_p90", "frac_rbd_002"]:
            orden = sorted(rr, key=lambda r: -r[chave])
            pos = [(r["data"][:10], i + 1) for i, r in enumerate(orden) if no_evento(r["data"])]
            vals = np.array([r[chave] for r in rr])
            print(f"\n== {bn} por {chave}: mediana {np.median(vals):.5f} p90 {np.percentile(vals, 90):.5f}"
                  f" (n={len(rr)}) | eventos (posição): {pos}")
            print("   top 15:", [(r["data"][:10], r[chave]) for r in orden[:15]])


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"tempo {time.time() - t0:.0f}s")
