"""Imprime as observações de uma zona em CSV (só leitura). Uso: python -m monitor.exportar esteves"""
import sys
from . import store

zona = sys.argv[1]
obs = store.observacoes(zona)
cols = ["data", "sensor", "valid_frac", "ndci_p50", "ndci_p90", "b04_p50", "fai_p90"]
print("CSV_INICIO")
print(",".join(cols))
for o in obs:
    print(",".join("" if o.get(c) is None else str(o.get(c)) for c in cols))
print("CSV_FIM")
