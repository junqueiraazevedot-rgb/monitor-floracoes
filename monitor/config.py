"""Configuração do monitor de florações (zonas, limiares e credenciais)."""
import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ZONAS_GEOJSON = ROOT / "data" / "zonas.geojson"

# Credenciais (vêm de variáveis de ambiente / secrets do GitHub)
CDSE_CLIENT_ID = os.getenv("CDSE_CLIENT_ID", "")
CDSE_CLIENT_SECRET = os.getenv("CDSE_CLIENT_SECRET", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
EMAIL_TO = [e.strip() for e in os.getenv("EMAIL_TO", "").split(",") if e.strip()]
PAINEL_URL = os.getenv("PAINEL_URL", "")

# Qualidade mínima de uma imagem para entrar na análise
MIN_VALID_FRAC = 0.40        # pelo menos 40% da zona sem nuvem / com água válida

# Linha de base sazonal
JANELA_SAZONAL_DIAS = 30     # usa observações a ±30 dias do mesmo dia do ano (todos os anos)
EXCLUI_RECENTES_DIAS = 30    # ignora ±30 dias em torno da data avaliada (o próprio evento não contamina a base)
MIN_OBS_BASE = 6             # mínimo de observações para a base valer
SPREAD_MIN = 0.008           # piso do desvio robusto (evita alertas com base muito estável)

# Limiares por tipo de área.
#  metrica: qual estatística da zona é comparada com a base
#    - p50: mediana da zona (floração espalhada; lagoas)
#    - p90: percentil 90 (manchas que ocupam parte da zona; baías grandes)
#  z / delta: o valor precisa passar dos DOIS (z-score robusto e diferença absoluta de NDCI)
LIMIARES = {
    "lagoa": {"metricas": ["ndci_p50", "ndci_p90"],
              "atencao": {"z": 2.0, "delta": 0.015},
              "alerta":  {"z": 3.0, "delta": 0.025}},
    "baia":  {"metricas": ["ndci_p90", "ndci_p50"],
              "atencao": {"z": 2.0, "delta": 0.02},
              "alerta":  {"z": 3.0, "delta": 0.035}},
}

# Assinaturas extras
ESCURA_FATOR_B04 = 0.70      # "água preta" (Karenia): vermelho < 70% da base junto com NDCI alto
ESCUMA_FAI_P90 = 0.02        # material flutuante / escuma


def zonas():
    fc = json.loads(ZONAS_GEOJSON.read_text())
    return fc["features"]
