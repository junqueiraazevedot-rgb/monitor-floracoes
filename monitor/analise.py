"""Linha de base sazonal e detecção de anomalias por zona.

Para cada observação (zona, data) a base é a mediana das observações da mesma zona
a ±JANELA_SAZONAL_DIAS do mesmo dia do ano, em todos os anos, excluindo os
EXCLUI_RECENTES_DIAS anteriores (para um evento em curso não puxar a base para cima).
O desvio é o MAD robusto (1,4826 × mediana dos desvios absolutos).
"""
import datetime as dt
import statistics

from . import config

NIVEIS = ["normal", "atencao", "alerta"]


def _doy_dist(a: dt.date, b: dt.date) -> int:
    d = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(d, 365 - d)


def _mad(vals, med):
    return 1.4826 * statistics.median([abs(v - med) for v in vals])


def base_para(obs, alvo: dt.date, metrica: str):
    """obs: lista de dicts com 'data' (date) e métricas. Retorna (mediana, spread, n) ou None."""
    vals = [o[metrica] for o in obs
            if o.get(metrica) is not None
            and o["valid_frac"] >= config.MIN_VALID_FRAC
            and _doy_dist(o["data"], alvo) <= config.JANELA_SAZONAL_DIAS
            # o próprio período do evento (±EXCLUI dias, no mesmo ano) não entra na base
            and abs((o["data"] - alvo).days) > config.EXCLUI_RECENTES_DIAS]
    if len(vals) < config.MIN_OBS_BASE:
        return None
    med = statistics.median(vals)
    return med, max(_mad(vals, med), config.SPREAD_MIN), len(vals)


def _nivel(valor, med, spread, lim):
    delta = valor - med
    z = delta / spread
    nivel = "normal"
    for nome in ("atencao", "alerta"):
        if z >= lim[nome]["z"] and delta >= lim[nome]["delta"]:
            nivel = nome
    return nivel, z, delta


def avaliar(obs, tipo_zona: str):
    """Avalia todas as observações de UMA zona. Retorna uma linha de avaliação por data válida."""
    lim = config.LIMIARES[tipo_zona]
    saida = []
    for o in sorted(obs, key=lambda x: x["data"]):
        if o["valid_frac"] < config.MIN_VALID_FRAC:
            continue
        melhor = None
        for m in lim["metricas"]:
            if o.get(m) is None:
                continue
            b = base_para(obs, o["data"], m)
            if not b:
                continue
            med, spread, n = b
            nivel, z, delta = _nivel(o[m], med, spread, lim)
            cand = {"metrica": m, "valor": o[m], "base": med, "spread": spread, "n_base": n,
                    "z": z, "delta": delta, "nivel": nivel}
            if melhor is None or (NIVEIS.index(nivel), z) > (NIVEIS.index(melhor["nivel"]), melhor["z"]):
                melhor = cand
        if melhor is None:
            continue
        # assinaturas extras
        sinais = []
        if melhor["nivel"] != "normal" and o.get("b04_p50") is not None:
            b4 = base_para(obs, o["data"], "b04_p50")
            if b4 and o["b04_p50"] < config.ESCURA_FATOR_B04 * b4[0]:
                sinais.append("agua_escura")      # padrão tipo Karenia: escura + clorofila alta
        if o.get("fai_p90") is not None and o["fai_p90"] > config.ESCUMA_FAI_P90:
            sinais.append("escuma")
        melhor.update({"data": o["data"], "valid_frac": o["valid_frac"], "sinais": sinais})
        saida.append(melhor)
    return saida
