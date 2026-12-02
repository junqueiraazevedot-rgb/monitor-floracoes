"""Linha de base sazonal e detecção de anomalias por zona.

Para cada observação (zona, data) a base é a mediana das observações da mesma zona
a ±JANELA_SAZONAL_DIAS do mesmo dia do ano, em todos os anos, excluindo ±EXCLUI_RECENTES_DIAS
em torno da própria data (para um evento em curso não puxar a base para cima).
O desvio é o MAD robusto (1,4826 × mediana dos desvios absolutos), com um piso por índice.
"""
import datetime as dt
import statistics

from . import config

NIVEIS = ["normal", "atencao", "alerta"]
SPREAD_MIN = {"ndci": config.SPREAD_MIN, "mci": 0.0005, "ndni": 0.015, "b04": 0.002, "r665": 0.002,
              "meso": 0.02, "trico": 5.0, "coco": 10.0, "noct": 1.0, "adg443": 0.08, "chlnn": 0.08, "sst": 0.5}


def _familia(metrica):
    return metrica.split("_")[0]


def _doy_dist(a: dt.date, b: dt.date) -> int:
    d = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(d, 365 - d)


def _mad(vals, med):
    return 1.4826 * statistics.median([abs(v - med) for v in vals])


def base_para(obs, alvo: dt.date, metrica: str, min_valid=None):
    """obs: lista de dicts com 'data' (date) e métricas. Retorna (mediana, spread, n) ou None."""
    min_valid = config.MIN_VALID_FRAC if min_valid is None else min_valid
    vals = [o[metrica] for o in obs
            if o.get(metrica) is not None
            and o["valid_frac"] >= min_valid
            and _doy_dist(o["data"], alvo) <= config.JANELA_SAZONAL_DIAS
            # o próprio período do evento (±EXCLUI dias) não entra na base
            and abs((o["data"] - alvo).days) > config.EXCLUI_RECENTES_DIAS]
    if len(vals) < config.MIN_OBS_BASE:
        return None
    med = statistics.median(vals)
    return med, max(_mad(vals, med), SPREAD_MIN.get(_familia(metrica), config.SPREAD_MIN)), len(vals)


def _delta_min(lim_nivel, metrica):
    d = lim_nivel["delta"]
    return d[_familia(metrica)] if isinstance(d, dict) else d


def _nivel(valor, med, spread, lim, metrica):
    delta = (med - valor) if _familia(metrica) in config.FAMILIAS_DESCENDENTES else (valor - med)
    z = delta / spread
    nivel = "normal"
    for nome in ("atencao", "alerta"):
        if z >= lim[nome]["z"] and delta >= _delta_min(lim[nome], metrica):
            nivel = nome
    return nivel, z, delta


def avaliar(obs, tipo_zona: str, zona_id: str | None = None):
    """Avalia todas as observações de UMA zona. Retorna uma linha de avaliação por data válida."""
    lim = config.LIMIARES[tipo_zona]
    absol = config.LIMIAR_ABSOLUTO.get(zona_id, {})
    vfs = sorted(o["valid_frac"] for o in obs if o.get("valid_frac") is not None)
    vmax = vfs[int(0.95 * (len(vfs) - 1))] if vfs else 1.0
    vmax = vmax if vmax > 0 else 1.0
    min_valid = config.MIN_VALID_POR_TIPO.get(tipo_zona, config.MIN_VALID_FRAC) * vmax
    saida = []
    for o in sorted(obs, key=lambda x: x["data"]):
        if o["valid_frac"] < min_valid:
            continue
        cands = []
        for m in lim["metricas"]:
            if o.get(m) is None:
                continue
            b = base_para(obs, o["data"], m, min_valid)
            if not b:
                continue
            med, spread, n = b
            nivel, z, delta = _nivel(o[m], med, spread, lim, m)
            cands.append({"metrica": m, "valor": o[m], "base": med, "spread": spread, "n_base": n,
                          "z": z, "delta": delta, "nivel": nivel})
        # limite fixo: sobe o nível mesmo se a linha de base estiver "contaminada" por anos ruins
        fixo = False
        for m, niv in absol.items():
            v = o.get(m)
            if v is None:
                continue
            n_abs = "alerta" if v >= niv["alerta"] else "atencao" if v >= niv["atencao"] else "normal"
            if n_abs == "normal":
                continue
            c = next((c for c in cands if c["metrica"] == m), None)
            if c is None:
                c = {"metrica": m, "valor": v, "base": None, "spread": None, "n_base": 0,
                     "z": 0.0, "delta": None, "nivel": "normal"}
                cands.append(c)
            if NIVEIS.index(n_abs) > NIVEIS.index(c["nivel"]):
                c["nivel"] = n_abs
                fixo = True
        if not cands:
            continue
        melhor = max(cands, key=lambda c: (NIVEIS.index(c["nivel"]), c["z"]))
        acima = {_familia(c["metrica"]) for c in cands if c["nivel"] != "normal"}

        sinais = ["limite_fixo"] if fixo else []
        if acima & {"ndni", "noct"}:
            sinais.append("noctiluca")                 # mar: assinatura de Noctiluca
        if {"adg443", "sst"} <= acima:
            sinais.append("agua_do_sul")               # mar: água fria e rica em matéria orgânica (pluma do sul)
        elif "adg443" in acima:
            sinais.append("materia_organica")
        elif "sst" in acima:
            sinais.append("agua_fria")
        if "mci" in acima:
            sinais.append("clorofila_alta")            # mar: dinoflagelado / alta biomassa
        if "meso" in acima:
            sinais.append("mesodinium")                # mar: água vermelho-escura
        if "trico" in acima:
            sinais.append("trichodesmium")             # mar: escuma de cianobactéria
        if "coco" in acima:
            sinais.append("cocolitoforideo")           # mar: água turquesa leitosa
        # "água preta" tipo Karenia: clorofila alta + vermelho bem abaixo do normal
        for campo, fator in (("b04_p50", config.ESCURA_FATOR_B04), ("r665_p50", config.ESCURA_FATOR_R665)):
            if acima & {"ndci", "mci"} and o.get(campo) is not None:
                bb = base_para(obs, o["data"], campo, min_valid)
                if bb and o[campo] < fator * bb[0]:
                    sinais.append("agua_escura")
        if o.get("fai_p90") is not None and o["fai_p90"] > config.ESCUMA_FAI_P90:
            sinais.append("escuma")

        melhor.update({"data": o["data"], "valid_frac": o["valid_frac"], "sinais": sinais})
        saida.append(melhor)
    return saida
