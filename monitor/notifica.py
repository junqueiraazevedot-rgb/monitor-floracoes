"""Envio de alertas por e-mail (SMTP)."""
import smtplib
import ssl
from email.mime.text import MIMEText

from . import config

ROTULO = {"atencao": "ATENÇÃO", "alerta": "ALERTA"}
SINAIS = {"agua_escura": "água escura com clorofila alta (padrão tipo Karenia)",
          "escuma": "material flutuante / escuma na superfície",
          "noctiluca": "assinatura de Noctiluca (mancha alaranjada)",
          "clorofila_alta": "clorofila muito alta (dinoflagelado / alta biomassa)",
          "limite_fixo": "acima do limite fixo de clorofila da zona",
          "mesodinium": "água vermelho-escura (padrão tipo Mesodinium rubrum)",
          "trichodesmium": "escuma na superfície sem turbidez (padrão tipo Trichodesmium)",
          "cocolitoforideo": "água turquesa leitosa (padrão de cocolitoforídeo)",
          "pluma_do_sul": "pluma do sul: água fria, com matéria orgânica e clorofila acima do normal por 2+ semanas em 3+ setores (condição associada a Dinophysis)",
          "materia_organica": "matéria orgânica dissolvida acima do normal",
          "agua_fria": "temperatura da superfície abaixo do normal"}
INDICE = {"ndci": "NDCI", "mci": "MCI", "ndni": "NDNI", "meso": "Índice Mesodinium",
          "trico": "Área com escuma", "coco": "Área com cocolitoforídeo", "noct": "Área com Noctiluca (v2)", "noct3": "Área com Noctiluca (v3)",
          "adg443": "Matéria orgânica dissolvida (log10)", "pluma": "Setores com pluma do sul", "chlnn": "Clorofila NN (log10)", "sst": "Temperatura (°C)"}
TRECHO = {"p50": "mediana da zona", "p90": "manchas mais fortes (p90)", "p99": "manchas mais fortes (p99)",
          "km2": "km² no setor"}


def link_copernicus(zona_props, data, centro):
    lon, lat = centro
    zoom = {"lagoa": 14, "baia": 12, "mar": 9}[zona_props["tipo"]]
    ds = "S3OLCI_CDAS" if zona_props.get("sensor") == "S3" else "S2_L2A_CDAS"
    return (f"https://browser.dataspace.copernicus.eu/?zoom={zoom}&lat={lat:.4f}&lng={lon:.4f}"
            f"&datasetId={ds}&fromTime={data}T00%3A00%3A00.000Z&toTime={data}T23%3A59%3A59.999Z"
            f"&layerId=1_TRUE_COLOR&dateMode=SINGLE")


def enviar(itens):
    """itens: lista de (props_zona, avaliacao, centro_lonlat)."""
    if not itens or not (config.SMTP_USER and config.SMTP_PASS and config.EMAIL_TO):
        return False
    pior = "alerta" if any(a["nivel"] == "alerta" for _, a, _ in itens) else "atencao"
    nomes = ", ".join(sorted({p["nome"] for p, _, _ in itens}))
    assunto = f"[{ROTULO[pior]}] Possível floração — {nomes}"
    linhas = ["<h2>Monitor de florações por satélite</h2>"]
    for p, a, c in itens:
        extra = "".join(f"<li>{SINAIS[s]}</li>" for s in a["sinais"])
        fm = ".0f" if a["metrica"].endswith("km2") else ".4f"
        linhas.append(
            f"<h3>{ROTULO[a['nivel']]} · {p['nome']} · {a['data']}</h3>"
            f"<ul><li>{INDICE[a['metrica'].split('_')[0]]} – {TRECHO[a['metrica'].split('_')[1]]}: "
            f"<b>{a['valor']:{fm}}</b> "
            + (f"(normal para a época: {a['base']:{fm}}; {a['z']:+.1f} desvios)" if a.get('base') is not None
               else "(acima do limite fixo)") + "</li>"
            f"<li>Área da zona sem nuvem: {a['valid_frac'] * 100:.0f}%</li>{extra}</ul>"
            f"<p><a href='{link_copernicus(p, a['data'], c)}'>Ver a imagem no Copernicus Browser</a></p>")
    if config.PAINEL_URL:
        linhas.append(f"<p><a href='{config.PAINEL_URL}'>Abrir o painel</a></p>")
    linhas.append("<p style='color:#777'>Indicação óptica automática — confirmar com amostra de campo.</p>")
    msg = MIMEText("\n".join(linhas), "html", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = assunto, config.SMTP_USER, ", ".join(config.EMAIL_TO)
    with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, context=ssl.create_default_context()) as s:
        s.login(config.SMTP_USER, config.SMTP_PASS)
        s.sendmail(config.SMTP_USER, config.EMAIL_TO, msg.as_string())
    return True
