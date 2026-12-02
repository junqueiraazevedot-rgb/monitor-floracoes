"""Indicador de "pluma do sul" (condição associada a florações de Dinophysis), por setor do mar.

Diferente dos outros indicadores, não olha um dia isolado: usa a MEDIANA MÓVEL de 15 dias de
três variáveis do Sentinel-3 e compara com a mesma época dos OUTROS anos:
  adg443_p50 (matéria orgânica dissolvida, log10)  -> anomalia para CIMA
  sst_p90    (temperatura da superfície, °C)         -> anomalia para BAIXO
  chlnn_p50  (clorofila rede neural, log10)          -> anomalia para CIMA
Um dia fica "com pluma" quando as três estão anômalas ao mesmo tempo; o alerta exige que a
condição se mantenha (o mesmo dia 15 dias antes também com pluma).
Calibrado com o inverno de 2024 (enchente do RS) contra 2022, 2023 e 2025.
"""
import datetime as dt
import statistics

JANELA = 15            # dias da mediana móvel
MIN_OBS_JANELA = 3     # dias com dado dentro da janela
SAZONAL = 30           # ± dias do ano para a linha de base
MIN_ANOS_BASE = 2      # anos diferentes na base
VARS = {  # variável: (sentido, delta mínimo, desvio mínimo)
    "adg443_p50": (+1, 0.12, 0.06),
    "sst_p90": (-1, 1.0, 0.4),
    "chlnn_p50": (+1, 0.15, 0.08),
}
Z_MIN = 1.5


def _doy_dist(a, b):
    d = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(d, 365 - d)


def medianas_moveis(obs, min_valid=0.15):
    """obs: dicts com data (date), valid_frac e as variáveis. Retorna {data: {var: mediana 15 d}}."""
    serie = {v: sorted((o["data"], o[v]) for o in obs
                       if o.get(v) is not None and (o.get("valid_frac") or 0) >= min_valid) for v in VARS}
    datas = sorted({o["data"] for o in obs})
    saida = {}
    for d in datas:
        lin = {}
        for v, pontos in serie.items():
            janela = [x for (dd, x) in pontos if 0 <= (d - dd).days < JANELA]
            if len(janela) >= MIN_OBS_JANELA:
                lin[v] = statistics.median(janela)
        if lin:
            saida[d] = lin
    return saida


def avaliar_pluma(obs):
    """Retorna lista de {data, pluma(bool), alerta(bool), anomalias{var: (valor, base, z)}}."""
    mm = medianas_moveis(obs)
    res = {}
    for d, lin in mm.items():
        anom, completas = {}, 0
        for v, (sentido, dmin, smin) in VARS.items():
            if v not in lin:
                continue
            base = [x[v] for dd, x in mm.items() if v in x and dd.year != d.year and _doy_dist(dd, d) <= SAZONAL]
            anos = {dd.year for dd, x in mm.items() if v in x and dd.year != d.year and _doy_dist(dd, d) <= SAZONAL}
            if len(anos) < MIN_ANOS_BASE or len(base) < 10:
                continue
            completas += 1
            med = statistics.median(base)
            mad = 1.4826 * statistics.median([abs(b - med) for b in base])
            delta = sentido * (lin[v] - med)
            z = delta / max(mad, smin)
            anom[v] = (round(lin[v], 3), round(med, 3), round(z, 2), z >= Z_MIN and delta >= dmin)
        pluma = completas == len(VARS) and all(a[3] for a in anom.values())
        res[d] = {"data": d, "pluma": pluma, "anomalias": anom}
    datas_pluma = sorted(d for d, r in res.items() if r["pluma"])
    for d, r in res.items():
        # persistência: houve pluma também cerca de 15 dias antes (entre 10 e 20 dias)
        r["alerta"] = r["pluma"] and any(10 <= (d - p).days <= 20 for p in datas_pluma)
    return [res[d] for d in sorted(res)]


# --- regra calibrada (2022–2026) ----------------------------------------------------------------
# Um dia do setor "tem pluma" quando a soma das anomalias (z, só no sentido da pluma) passa de
# SOMA_Z e pelo menos duas das três variáveis têm z ≥ 1. Exige persistência (pluma também 10–20
# dias antes) e, para virar sinal regional, pelo menos MIN_SETORES setores ao mesmo tempo (±7 dias)
# entre abril e setembro (estação do Dinophysis). Com isso acendem: abr–mai/2022 (floração de
# Dinophysis de outono/2022, Mafra et al. 2026) e ago–set/2024 (pós-enchente); o pico de 2024 em SC
# foi em meados de julho, então em 2024 o sinal veio junto/depois, não antes.
SOMA_Z = 3.5
MIN_SETORES = 3
MESES = range(4, 10)


def dias_com_pluma(res):
    flag = []
    for r in res:
        a = r["anomalias"]
        if len(a) < len(VARS):
            continue
        zs = [max(0.0, x[2]) for x in a.values()]
        if sum(zs) >= SOMA_Z and sum(1 for x in zs if x >= 1.0) >= 2:
            flag.append(r["data"])
    return {d for d in flag if any(10 <= (d - p).days <= 20 for p in flag)}


def regional(dias_por_setor):
    """dias_por_setor: {zona: set(datas)}. Retorna {zona: {data: n_setores}} só para os dias regionais."""
    saida = {}
    for z, dias in dias_por_setor.items():
        for d in dias:
            if d.month not in MESES:
                continue
            n = sum(1 for zz, dd in dias_por_setor.items() if any(abs((d - x).days) <= 7 for x in dd))
            if n >= MIN_SETORES:
                saida.setdefault(z, {})[d] = n
    return saida
