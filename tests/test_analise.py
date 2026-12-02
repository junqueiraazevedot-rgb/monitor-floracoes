"""Teste com a floração da Lagoa dos Esteves (23/09/2024).

2024: valores medidos nas imagens Sentinel-2 (NDCI mediano da lagoa).
2021-2023: anos sem evento registrado, simulados em torno da base de agosto/2024
(0,016 ± 0,004) só para o teste ter linha de base sazonal; no sistema real eles
vêm da coleta histórica.
"""
import datetime as dt, random
from monitor import analise

D = dt.date
reais_2024 = {D(2024,8,1):.031, D(2024,8,11):.016, D(2024,8,16):.016, D(2024,8,21):.014,
              D(2024,8,26):.014, D(2024,8,31):.021, D(2024,9,30):.049, D(2024,10,5):.035,
              D(2024,10,25):.035, D(2024,10,30):.028, D(2024,11,9):.024, D(2024,11,14):.035}

def obs_teste():
    random.seed(1)
    obs = []
    for ano in (2021, 2022, 2023):
        d = D(ano, 7, 20)
        while d < D(ano, 12, 1):
            obs.append({"data": d, "valid_frac": 0.9, "ndci_p50": 0.016 + random.gauss(0, 0.004),
                        "ndci_p90": 0.04 + random.gauss(0, 0.006)})
            d += dt.timedelta(days=10)
    for d, v in reais_2024.items():
        obs.append({"data": d, "valid_frac": 0.9, "ndci_p50": v, "ndci_p90": v + 0.025})
    return obs

def test_floracao_esteves_2024():
    res = {r["data"]: r for r in analise.avaliar(obs_teste(), "lagoa") if r["data"].year == 2024}
    for d in sorted(res):
        r = res[d]
        print(d, f'{r["metrica"]} valor={r["valor"]:.3f} base={r["base"]:.3f} z={r["z"]:+.1f} -> {r["nivel"]}')
    assert res[D(2024,9,30)]["nivel"] == "alerta"
    assert res[D(2024,10,5)]["nivel"] in ("atencao", "alerta")
    assert res[D(2024,8,21)]["nivel"] == "normal"
    assert res[D(2024,8,26)]["nivel"] == "normal"

if __name__ == "__main__":
    test_floracao_esteves_2024(); print("OK")


def test_mar_noctiluca():
    """Setor do mar com mancha de Noctiluca simulada (área com NDNI corrigido dispara, MCI normal)."""
    random.seed(2)
    obs = []
    for ano in (2022, 2023, 2024, 2025):
        d = D(ano, 6, 1)
        while d < D(ano, 9, 30):
            obs.append({"data": d, "valid_frac": 0.5, "mci_p90": 0.001 + random.gauss(0, .0003),
                        "mci_p99": 0.002 + random.gauss(0, .0005), "noct_km2": max(0.0, random.gauss(0.3, 0.4)),
                        "r665_p50": 0.03})
            d += dt.timedelta(days=3)
    obs.append({"data": D(2025, 7, 20), "valid_frac": 0.4, "mci_p90": 0.0012, "mci_p99": 0.0025,
                "noct_km2": 15.0, "r665_p50": 0.031})
    r = {x["data"]: x for x in analise.avaliar(obs, "mar")}[D(2025, 7, 20)]
    print("mar:", r["metrica"], r["nivel"], r["sinais"])
    assert r["nivel"] == "alerta" and "noctiluca" in r["sinais"]

if __name__ == "__main__":
    test_mar_noctiluca(); print("OK mar")
