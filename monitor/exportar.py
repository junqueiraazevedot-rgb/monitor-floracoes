"""Exporta dados em CSV no log (só leitura).
Uso: python -m monitor.exportar esteves      -> observações da zona
     python -m monitor.exportar todas        -> observações de todas as zonas
     python -m monitor.exportar avaliacoes   -> todas as avaliações acima do normal"""
import sys
import requests
from . import store, config

alvo = sys.argv[1]
print("CSV_INICIO")
if alvo == "avaliacoes":
    todos, ini = [], 0
    while True:
        r = requests.get(f"{config.SUPABASE_URL}/rest/v1/avaliacoes",
                         params={"nivel": "neq.normal", "select": "zona,data,nivel,metrica,valor,base,z,sinais,valid_frac",
                                 "order": "zona,data"}, headers=store._h({"Range": f"{ini}-{ini + 999}"}), timeout=120)
        r.raise_for_status()
        todos += r.json()
        if len(r.json()) < 1000:
            break
        ini += 1000
    print("zona,data,nivel,metrica,valor,base,z,sinais,valid_frac")
    for a in todos:
        print(",".join(str(a[k]) if k != "sinais" else "|".join(a[k] or []) for k in
                       ["zona", "data", "nivel", "metrica", "valor", "base", "z", "sinais", "valid_frac"]))
else:
    zonas = [z["properties"]["id"] for z in config.zonas()] if alvo == "todas" else [alvo]
    cols = ["zona", "data", "sensor", "valid_frac", "ndci_p50", "ndci_p90", "b04_p50", "fai_p90",
            "mci_p50", "mci_p90", "mci_p99", "ndni_p90", "ndni_p99", "r665_p50",
            "noct_km2", "noct3_km2", "adg443_p50", "chlnn_p50", "sst_p90"]
    print(",".join(cols))
    for zid in zonas:
        for o in store.observacoes(zid):
            print(",".join("" if o.get(c) is None else str(o.get(c)) for c in cols))
print("CSV_FIM")
