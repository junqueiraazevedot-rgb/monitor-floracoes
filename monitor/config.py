"""Configuração do monitor de florações (zonas, limiares e credenciais)."""
import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ZONAS_GEOJSON = ROOT / "data" / "zonas.geojson"

# Histórico padrão (linha de base). Começar em 2022 poupa a cota gratuita do Copernicus.
HISTORICO_INICIO = "2022-01-01"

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
    # Mar aberto (Sentinel-3): olha as manchas mais fortes de cada setor.
    #  mci_*  -> dinoflagelado / alta biomassa com clorofila (unidades de reflectância TOA)
    #  ndni_* -> Noctiluca vermelha
    #  meso_*  -> Mesodinium rubrum (água vermelho-escura)
    #  trico_km2 -> área com escuma tipo Trichodesmium (km²); coco_km2 -> área com cocolitoforídeo (km²)
    # meso_p99 e coco_km2 continuam sendo coletados, mas saíram da avaliação: no PR acenderam
    # em ~15% dos dias (névoa/aerossol confunde o sinal no topo da atmosfera). Recalibrar antes de voltar.
    # nível 2 / SLSTR: noct_km2 (área com NDNI corrigido > 0,2), adg443_p50 (matéria orgânica dissolvida),
    # chlnn_p50 (clorofila rede neural, log10), sst_p90 (°C; anomalia é para BAIXO = água fria)
    # adg443/chlnn/sst entram só no indicador de pluma (monitor/pluma.py, médias de 15 dias):
    # dia a dia eles geravam muito ruído
    # ndni_p99 (Noctiluca no topo da atmosfera, p99 do setor) saiu: não detectou jul/2024
    "mar":   {"metricas": ["mci_p99", "mci_p90", "trico_km2", "noct_km2", "noct3_km2"],
              "atencao": {"z": 2.5, "delta": {"mci": 0.002, "ndni": 0.05, "meso": 0.05, "trico": 20, "coco": 50,
                                              "noct": 3, "noct3": 3, "adg443": 0.25, "chlnn": 0.25, "sst": 1.5}},
              "alerta":  {"z": 3.5, "delta": {"mci": 0.004, "ndni": 0.10, "meso": 0.10, "trico": 60, "coco": 200,
                                              "noct": 8, "noct3": 8, "adg443": 0.40, "chlnn": 0.40, "sst": 2.5}}},
}

# Mínimo de cobertura sem nuvem por tipo de zona (setores do mar são grandes: 25% já é muita área)
# Fração mínima visível, RELATIVA ao máximo que a zona costuma ter (p95 do valid_frac da zona):
# algumas zonas nunca passam de ~49% de pixels "válidos" por causa da grade/borda.
MIN_VALID_POR_TIPO = {"lagoa": 0.50, "baia": 0.50, "mar": 0.30}

# Limites fixos (independem da linha de base). Evitam que anos ruins seguidos "normalizem" a floração.
# Esteves, calibrado com eventos relatados: set/2024, nov/2024, jun/2026, out/2026, nov/2026.
LIMIAR_ABSOLUTO = {"esteves": {"ndci_p50": {"atencao": 0.035, "alerta": 0.05}}}

# Assinaturas extras
ESCURA_FATOR_B04 = 0.70      # "água preta" (Karenia): vermelho < 70% da base junto com NDCI alto
ESCUMA_FAI_P90 = 0.02        # material flutuante / escuma
ESCURA_FATOR_R665 = 0.80     # mar: vermelho < 80% do normal junto com MCI alto -> tipo Karenia


def zonas():
    fc = json.loads(ZONAS_GEOJSON.read_text())
    return fc["features"]

# Zonas ainda em calibração: são avaliadas e aparecem no painel, mas não mandam e-mail.
ZONAS_EM_TESTE = {"conceicao_cima", "conceicao_canal", "conceicao_dentro"}
# Indicadores novos, ainda sem calibração com eventos conhecidos: aparecem no painel, mas sozinhos não mandam e-mail.
FAMILIAS_EM_TESTE = {"meso", "trico", "coco", "noct", "noct3", "adg443", "chlnn", "sst", "pluma"}
# famílias em que a anomalia é para baixo (valor menor que o normal)
FAMILIAS_DESCENDENTES = {"sst"}
