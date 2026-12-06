"""Experimento (só leitura): detector de Karenia nas baías por "manchas escuras".

Ideia: a Karenia densa escurece a água (absorve muito, espalha pouco), ao contrário do
sedimento, que clareia. Para cada cena Sentinel-2 (Planetary Computer, sem cota) mede,
em cada baía, a área de pixels bem mais escuros que a água ao redor (raio ~1 km),
agrupados em manchas/filamentos. Também calcula o NDCI (clorofila) separado.

Saída: CSV no log entre CSV_INICIO e CSV_FIM. Uso: python -m monitor.teste_karenia
"""
import datetime as dt
import json
import os
import sys
import time

import numpy as np
import planetary_computer
import pystac_client
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.windows import from_bounds
from scipy import ndimage
from shapely.geometry import shape
from shapely.ops import transform, unary_union

INICIO = os.environ.get("KAR_INICIO", "2019-01-01")
FIM = os.environ.get("KAR_FIM", dt.date.today().isoformat())
MAX_NUVEM = float(os.environ.get("KAR_MAX_NUVEM", "50"))
RES = 20.0                       # m (lê os 10 m já reduzidos)
SIGMA_M = 800.0                  # escala do "fundo" local
LIMIAR_ESCURO = -0.15            # 15% mais escuro que o entorno
MIN_PIX = 15                     # mancha mínima (15 px de 20 m = 0,006 km²)
PIX_KM2 = (RES / 1000) ** 2
BAIAS = {"baia_norte": ["baia_norte_oeste", "baia_norte_leste"],
         "baia_sul": ["baia_sul_oeste", "baia_sul_leste"]}
EVENTOS = ["2023-11-05", "2024-03-14", "2024-03-19", "2024-04-03", "2026-03-29", "2026-04-03",
           "2026-04-18", "2026-04-20", "2026-05-03"]

PARA = Transformer.from_crs(4326, 32722, always_xy=True).transform


def zonas():
    j = json.load(open("data/zonas.geojson"))
    geo = {f["properties"]["id"]: shape(f["geometry"]) for f in j["features"]}
    return {b: transform(PARA, unary_union([geo[z] for z in ids])) for b, ids in BAIAS.items()}


def ler(href, bounds, shape_out, resamp):
    with rasterio.open(href) as src:
        w = from_bounds(*bounds, transform=src.transform)
        return src.read(1, window=w, out_shape=shape_out, resampling=resamp, boundless=True,
                        fill_value=0).astype("float32")


def fundo(x, m, sigma_px):
    num = ndimage.gaussian_filter(np.where(m, x, 0), sigma_px)
    den = ndimage.gaussian_filter(m.astype("float32"), sigma_px)
    with np.errstate(invalid="ignore", divide="ignore"):
        return num / den


def main():
    zs = zonas()
    uniao = unary_union(list(zs.values()))
    minx, miny, maxx, maxy = uniao.buffer(1500).bounds
    minx, miny = np.floor(minx / RES) * RES, np.floor(miny / RES) * RES
    maxx, maxy = np.ceil(maxx / RES) * RES, np.ceil(maxy / RES) * RES
    W, H = int((maxx - minx) / RES), int((maxy - miny) / RES)
    tr = rasterio.transform.from_origin(minx, maxy, RES, RES)
    mascaras = {b: rasterize([(g, 1)], out_shape=(H, W), transform=tr).astype(bool) for b, g in zs.items()}
    na_baia = np.zeros((H, W), bool)
    for m in mascaras.values():
        na_baia |= m
    print(f"grade {W}x{H} px de {RES:.0f} m")

    cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
    bbox4326 = transform(Transformer.from_crs(32722, 4326, always_xy=True).transform, uniao).bounds
    itens = list(cat.search(collections=["sentinel-2-l2a"], bbox=bbox4326, datetime=f"{INICIO}/{FIM}",
                            query={"eo:cloud_cover": {"lt": MAX_NUVEM}, "s2:mgrs_tile": {"eq": "22JGQ"}}).items())
    por_data = {}
    for it in sorted(itens, key=lambda i: ("R038" in i.id, i.id)):  # prefere a órbita que cobre as baías inteiras
        por_data[it.datetime.date().isoformat()] = it
    datas = sorted(por_data)
    print(f"{len(datas)} cenas de {INICIO} a {FIM}")

    reg, escuros, validos, d60 = [], [], [], []
    H3, W3 = H // 3, W // 3
    sig = SIGMA_M / RES
    for n, d in enumerate(datas):
        it = planetary_computer.sign(por_data[d])   # assina na hora (o token expira em ~1 h)
        try:
            off = 1000.0 if it.properties.get("s2:processing_baseline", "00") >= "04.00" else 0.0
            b = (minx, miny, maxx, maxy)
            G = (ler(it.assets["B03"].href, b, (H, W), Resampling.average) - off) / 1e4
            R = (ler(it.assets["B04"].href, b, (H, W), Resampling.average) - off) / 1e4
            RE = (ler(it.assets["B05"].href, b, (H, W), Resampling.bilinear) - off) / 1e4
            scl = ler(it.assets["SCL"].href, b, (H, W), Resampling.nearest)
        except Exception as e:  # noqa: BLE001
            print(f"{d}: erro {e}", file=sys.stderr)
            continue
        nuvem = np.isin(scl, [8, 9, 10])
        perto_nuvem = ndimage.binary_dilation(nuvem, iterations=int(1000 / RES))
        valido = na_baia & (G > 0.003) & (R > 0) & ~np.isin(scl, [0, 1, 8, 9, 10]) & ~(np.isin(scl, [3]) & perto_nuvem) \
            & ~perto_nuvem & (G < 0.15)
        if valido.sum() < 0.2 * na_baia.sum():
            continue
        D = (G + R) / 2
        bg = fundo(D, valido, sig)
        rel = D / bg - 1
        esc = valido & (rel < LIMIAR_ESCURO)
        lab, nl = ndimage.label(esc, structure=np.ones((3, 3)))
        if nl:
            tam = ndimage.sum(esc, lab, index=np.arange(1, nl + 1))
            esc = np.isin(lab, np.nonzero(tam >= MIN_PIX)[0] + 1)
        ndci = (RE - R) / (RE + R + 1e-6)
        escuros.append(np.packbits(esc))
        Dm = np.where(valido, D, np.nan)[:H3 * 3, :W3 * 3].reshape(H3, 3, W3, 3)
        with np.errstate(all='ignore'):
            d60.append(np.nanmean(Dm, axis=(1, 3)).astype('float16'))
        validos.append(np.packbits(valido))
        for bn, m in mascaras.items():
            v = valido & m
            nv = int(v.sum())
            if nv < 0.3 * m.sum():
                continue
            reg.append({"data": d, "baia": bn, "valid_frac": round(nv / m.sum(), 3),
                        "escuro_km2_bruto": round(float((esc & m).sum()) * PIX_KM2, 3),
                        "D_p50": round(float(np.median(D[v])), 4),
                        "RG_p50": round(float(np.median((R / G)[v])), 3),
                        "ndci_p50": round(float(np.median(ndci[v])), 3),
                        "ndci_p90": round(float(np.percentile(ndci[v], 90)), 3),
                        "_i": len(escuros) - 1})
        if n % 20 == 0:
            print(f"{n}/{len(datas)} {d}", flush=True)

    # áreas que estão escuras com frequência (canal fundo, fundo vegetado, sombra de relevo) saem
    cont_e = np.zeros(H * W, np.int32)
    cont_v = np.zeros(H * W, np.int32)
    for e, v in zip(escuros, validos):
        cont_e += np.unpackbits(e)[:H * W]
        cont_v += np.unpackbits(v)[:H * W]
    with np.errstate(invalid="ignore", divide="ignore"):
        freq = cont_e / cont_v
    fixo = ((freq > 0.20) & (cont_v >= 15)).reshape(H, W)
    print(f"pixels sempre escuros removidos: {int(fixo.sum())} ({fixo.sum() * PIX_KM2:.2f} km²)")
    # climatologia: quão escuro cada lugar costuma ser (p25 do histórico, em 60 m)
    pilha = np.stack(d60).astype("float32")
    with np.errstate(all="ignore"):
        p25 = np.nanpercentile(pilha, 25, axis=0)
    del pilha
    for r in reg:
        e = np.unpackbits(escuros[r["_i"]])[:H * W].reshape(H, W) & ~fixo
        r["escuro_km2"] = round(float((e & mascaras[r["baia"]]).sum()) * PIX_KM2, 3)
        # v2: além de mais escuro que o entorno, mais escuro que o normal daquele lugar
        abaixo = np.zeros((H, W), bool)
        with np.errstate(invalid="ignore"):
            a = (d60[r["_i"]].astype("float32") < p25)
        abaixo[:H3 * 3, :W3 * 3] = np.repeat(np.repeat(a, 3, 0), 3, 1)
        r["escuro2_km2"] = round(float((e & abaixo & mascaras[r["baia"]]).sum()) * PIX_KM2, 3)
        m = mascaras[r["baia"]][:H3 * 3, :W3 * 3].reshape(H3, 3, W3, 3).any(axis=(1, 3))
        with np.errstate(invalid="ignore"):
            r["frac_abaixo_p25"] = round(float(np.nanmean(a[m])), 3)

    cols = ["data", "baia", "valid_frac", "escuro2_km2", "frac_abaixo_p25", "escuro_km2", "escuro_km2_bruto", "D_p50", "RG_p50", "ndci_p50", "ndci_p90"]
    print("CSV_INICIO")
    print(",".join(cols))
    for r in reg:
        print(",".join(str(r[c]) for c in cols))
    print("CSV_FIM")

    for bn in BAIAS:
        rr = sorted([r for r in reg if r["baia"] == bn], key=lambda r: -r["escuro2_km2"])
        print(f"\n== {bn}: 25 cenas com mais área escura (v2: entorno + normal do lugar) ==")
        for r in rr[:25]:
            print(r["data"], r["escuro2_km2"], "km² (v1", r["escuro_km2"], ") abaixo_p25", r["frac_abaixo_p25"],
                  " valid", r["valid_frac"], " ndci_p90", r["ndci_p90"])
        vals = np.array([r["escuro2_km2"] for r in rr])
        if len(vals):
            print(f"mediana {np.median(vals):.2f}  p90 {np.percentile(vals, 90):.2f}  p95 {np.percentile(vals, 95):.2f}")
        print("eventos:", [(r["data"], r["escuro2_km2"], r["frac_abaixo_p25"]) for r in rr if r["data"] in EVENTOS])
        print("ranking dos eventos:", [(r["data"], i + 1) for i, r in enumerate(rr) if r["data"] in EVENTOS], "de", len(rr))


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"tempo {time.time() - t0:.0f}s")
