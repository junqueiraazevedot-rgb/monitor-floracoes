"""Linha de comando do monitor.

  python -m monitor.run diario                 # últimos 10 dias, avalia e manda e-mail se houver alerta novo
  python -m monitor.run historico 2019-01-01   # coleta o histórico (padrão desde 2022), sem e-mail
  python -m monitor.run avaliar                # recalcula todas as avaliações (após mudar limiares)
  python -m monitor.run zonas                  # (re)publica os polígonos das zonas no Supabase
"""
import argparse
import re
import datetime as dt

from shapely.geometry import shape

from . import pluma, config, sentinelhub, store, analise, notifica


def publicar_zonas():
    linhas = [{**z["properties"], "geom": z["geometry"]} for z in config.zonas()]
    store.upsert("zonas", linhas, "id")
    print(f"{len(linhas)} zonas publicadas")


EXTRAS = {"noct_km2", "noct3_km2", "adg443_p50", "chlnn_p50", "sst_p90"}


def coletar(inicio: dt.date, fim: dt.date, tipos=None, zonas_ids=None, res_s3=300, so_extras=False):
    cli = sentinelhub.Cliente()
    falhas = []
    for z in config.zonas():
        zid = z["properties"]["id"]
        if tipos and z["properties"]["tipo"] not in tipos:
            continue
        if zonas_ids and zid not in zonas_ids:
            continue
        sensor = z["properties"].get("sensor", "S2")
        passo = 182 if sensor == "S2" else 45      # Sentinel-3 é diário e pesado: blocos menores
        existentes = ({o["data"].isoformat() for o in store.observacoes(zid) if o.get("sensor") == "S3"}
                      if so_extras and sensor == "S3" else set())
        a = inicio
        while a <= fim:
            b = min(fim, a + dt.timedelta(days=passo))
            try:
                linhas = [] if so_extras else cli.estatisticas(z["geometry"], a, b, sensor, res_s3)
                extras = sentinelhub.extras_mar(cli, z["geometry"], a, b, res_s3) if sensor == "S3" else []
            except sentinelhub.CotaEsgotada as e:
                print(f"PARANDO A COLETA: {e}")
                falhas.append((zid, a, fim))
                return falhas
            except RuntimeError as e:
                print(f"{zid}: {a}..{b} FALHOU ({e}) — segue para o próximo período")
                falhas.append((zid, a, b))
                a = b + dt.timedelta(days=1)
                continue
            # extras do mar (nível 2 + temperatura) entram na mesma linha da data
            por_data = {l["data"]: l for l in linhas}
            so_extra = []
            for e in extras:
                vf2 = e.pop("valid_frac_l2", None)
                if e["data"] in por_data:
                    por_data[e["data"]].update(e)
                elif e["data"] in existentes:
                    so_extra.append(e)                # linha já gravada: atualiza só as colunas novas
                else:
                    por_data[e["data"]] = {"data": e["data"], "sensor": "S3", "valid_frac": vf2 or 0, **e}
            for lote in (list(por_data.values()), so_extra):
                for l in lote:
                    l["zona"] = zid
                    l.setdefault("sensor", sensor)
                if lote:
                    cols = set().union(*lote)     # PostgREST exige o mesmo conjunto de colunas no lote
                    lote = [{c: l.get(c) for c in cols} for l in lote]
                    faltando = set()
                    for _ in range(len(EXTRAS) + 1):
                        try:
                            store.upsert("observacoes", lote, "zona,data,sensor")
                            break
                        except RuntimeError as e:
                            # coluna nova ainda não criada no Supabase: tira só ela e tenta de novo
                            m = re.search(r"find the '([a-z0-9_]+)' column", str(e))
                            if not m or m.group(1) not in EXTRAS or m.group(1) in faltando:
                                raise
                            faltando.add(m.group(1))
                            print(f"AVISO: coluna {m.group(1)} ainda não existe no Supabase; gravando sem ela")
                            lote = [{c: v for c, v in l.items() if c != m.group(1)} for l in lote]
                            lote = [l for l in lote if set(l) - {"zona", "data", "sensor"}]
                            if not lote:
                                break
            print(f"{zid}: {a}..{b} -> {len(linhas)} imagens, {len(extras)} com extras")
            a = b + dt.timedelta(days=1)
    if falhas:
        print(f"{len(falhas)} períodos falharam; rode de novo depois para completar.")
    return falhas


def avaliar(desde: dt.date | None = None, notificar=False):
    novos = []
    cache = {z["properties"]["id"]: store.observacoes(z["properties"]["id"]) for z in config.zonas()}
    # pluma do sul: precisa de todos os setores do mar juntos (sinal regional)
    dias_pluma = {zid: pluma.dias_com_pluma(pluma.avaliar_pluma(o)) for zid, o in cache.items()
                  if next(z for z in config.zonas() if z["properties"]["id"] == zid)["properties"]["tipo"] == "mar"}
    pluma_reg = pluma.regional(dias_pluma)
    for z in config.zonas():
        p = z["properties"]
        obs = cache[p["id"]]
        res = analise.avaliar(obs, p["tipo"], p["id"])
        for r in res:
            n = pluma_reg.get(p["id"], {}).get(r["data"])
            if n:
                r["sinais"].append("pluma_do_sul")
                if r["nivel"] == "normal":
                    r.update({"nivel": "atencao", "metrica": "pluma_setores", "valor": n, "base": None,
                              "spread": None, "n_base": 0, "z": 0.0, "delta": None})
        if desde:
            res = [r for r in res if r["data"] >= desde]
        ja = store.avaliacoes_existentes(p["id"], desde or dt.date(2000, 1, 1))
        linhas = []
        for r in res:
            antigo = ja.get(str(r["data"]))
            enviar = (notificar and p["id"] not in config.ZONAS_EM_TESTE and r["nivel"] != "normal"
                      and r["metrica"].split("_")[0] not in config.FAMILIAS_EM_TESTE) and not (antigo and antigo.get("notificado"))
            linhas.append({"zona": p["id"], "data": str(r["data"]), "metrica": r["metrica"],
                           "valor": r["valor"], "base": r["base"], "spread": r["spread"],
                           "n_base": r["n_base"], "z": round(r["z"], 2), "delta": r["delta"],
                           "nivel": r["nivel"], "sinais": r["sinais"], "valid_frac": r["valid_frac"],
                           "notificado": bool(antigo and antigo.get("notificado")) or enviar})
            if enviar:
                c = shape(z["geometry"]).representative_point()
                novos.append((p, r, (c.x, c.y)))
        store.upsert("avaliacoes", linhas, "zona,data")
        alertas = [l for l in linhas if l["nivel"] != "normal"]
        print(f"{p['id']}: {len(linhas)} avaliações, {len(alertas)} acima do normal")
    if novos:
        ok = notifica.enviar(novos)
        print(f"e-mail {'enviado' if ok else 'NÃO enviado (SMTP não configurado)'}: {len(novos)} itens")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diario"); d.add_argument("--dias", type=int, default=5)
    h = sub.add_parser("historico"); h.add_argument("inicio", nargs="?", default=config.HISTORICO_INICIO); h.add_argument("fim", nargs="?")
    h.add_argument("--tipos", default="", help="ex.: mar  ou  lagoa,baia (vazio = todos)")
    h.add_argument("--zonas", default="", help="ids separados por vírgula (vazio = todas)")
    h.add_argument("--leve", action="store_true", help="Sentinel-3 a 600 m: gasta 4x menos cota (para o histórico)")
    h.add_argument("--so-extras", action="store_true", help="mar: só nível 2 + temperatura (não refaz o nível 1)")
    sub.add_parser("avaliar")
    sub.add_parser("zonas")
    a = ap.parse_args()
    hoje = dt.date.today()
    if a.cmd == "diario":
        ini = hoje - dt.timedelta(days=a.dias)
        coletar(ini, hoje)
        avaliar(desde=ini, notificar=True)
    elif a.cmd == "historico":
        publicar_zonas()
        coletar(dt.date.fromisoformat(a.inicio), dt.date.fromisoformat(a.fim) if a.fim else hoje,
                [t for t in a.tipos.split(",") if t] or None, [z for z in a.zonas.split(",") if z] or None,
                600 if a.leve else 300, a.so_extras)
        avaliar()
    elif a.cmd == "zonas":
        publicar_zonas()
    else:
        avaliar()


if __name__ == "__main__":
    main()
