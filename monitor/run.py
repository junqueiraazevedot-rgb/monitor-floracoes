"""Linha de comando do monitor.

  python -m monitor.run diario                 # últimos 10 dias, avalia e manda e-mail se houver alerta novo
  python -m monitor.run historico 2019-01-01   # coleta o histórico (padrão desde 2022), sem e-mail
  python -m monitor.run avaliar                # recalcula todas as avaliações (após mudar limiares)
  python -m monitor.run zonas                  # (re)publica os polígonos das zonas no Supabase
"""
import argparse
import datetime as dt

from shapely.geometry import shape

from . import config, sentinelhub, store, analise, notifica


def publicar_zonas():
    linhas = [{**z["properties"], "geom": z["geometry"]} for z in config.zonas()]
    store.upsert("zonas", linhas, "id")
    print(f"{len(linhas)} zonas publicadas")


def coletar(inicio: dt.date, fim: dt.date, tipos=None, zonas_ids=None, res_s3=300):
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
        a = inicio
        while a <= fim:
            b = min(fim, a + dt.timedelta(days=passo))
            try:
                linhas = cli.estatisticas(z["geometry"], a, b, sensor, res_s3)
            except sentinelhub.CotaEsgotada as e:
                print(f"PARANDO A COLETA: {e}")
                falhas.append((zid, a, fim))
                return falhas
            except RuntimeError as e:
                print(f"{zid}: {a}..{b} FALHOU ({e}) — segue para o próximo período")
                falhas.append((zid, a, b))
                a = b + dt.timedelta(days=1)
                continue
            for l in linhas:
                l["zona"] = zid
            if linhas:
                cols = set().union(*linhas)       # PostgREST exige o mesmo conjunto de colunas no lote
                linhas = [{c: l.get(c) for c in cols} for l in linhas]
            store.upsert("observacoes", linhas, "zona,data,sensor")
            print(f"{zid}: {a}..{b} -> {len(linhas)} imagens")
            a = b + dt.timedelta(days=1)
    if falhas:
        print(f"{len(falhas)} períodos falharam; rode de novo depois para completar.")
    return falhas


def avaliar(desde: dt.date | None = None, notificar=False):
    novos = []
    for z in config.zonas():
        p = z["properties"]
        obs = store.observacoes(p["id"])
        res = analise.avaliar(obs, p["tipo"], p["id"])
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
                600 if a.leve else 300)
        avaliar()
    elif a.cmd == "zonas":
        publicar_zonas()
    else:
        avaliar()


if __name__ == "__main__":
    main()
