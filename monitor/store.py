"""Leitura/gravação no Supabase via REST (PostgREST)."""
import datetime as dt
import requests

from . import config


def _h(extra=None):
    h = {"apikey": config.SUPABASE_SERVICE_KEY,
         "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
         "Content-Type": "application/json"}
    h.update(extra or {})
    return h


def upsert(tabela, linhas, conflito):
    if not linhas:
        return
    for i in range(0, len(linhas), 500):
        r = requests.post(f"{config.SUPABASE_URL}/rest/v1/{tabela}?on_conflict={conflito}",
                          json=linhas[i:i + 500], timeout=120,
                          headers=_h({"Prefer": "resolution=merge-duplicates,return=minimal"}))
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase {tabela} {r.status_code}: {r.text[:300]}")


def observacoes(zona):
    linhas, ini = [], 0
    while True:
        r = requests.get(f"{config.SUPABASE_URL}/rest/v1/observacoes",
                         params={"zona": f"eq.{zona}", "select": "*", "order": "data"},
                         headers=_h({"Range": f"{ini}-{ini + 999}"}), timeout=120)
        r.raise_for_status()
        lote = r.json()
        linhas += lote
        if len(lote) < 1000:
            break
        ini += 1000
    for l in linhas:
        l["data"] = dt.date.fromisoformat(l["data"])
    return linhas


def avaliacoes_existentes(zona, desde: dt.date):
    r = requests.get(f"{config.SUPABASE_URL}/rest/v1/avaliacoes",
                     params={"zona": f"eq.{zona}", "data": f"gte.{desde}", "select": "data,nivel,notificado"},
                     headers=_h(), timeout=60)
    r.raise_for_status()
    return {x["data"]: x for x in r.json()}
