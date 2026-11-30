# Monitor de florações por satélite — SC

Acompanha, com imagens do Copernicus, florações em lagoas, baías e no mar de SC:

| Zona | Área | Alvo principal |
|---|---|---|
| `esteves` | Lagoa dos Esteves | cianobactéria |
| `conceicao_cima`, `conceicao_canal`, `conceicao_dentro` | Lagoa da Conceição | florações / escuma junto às pontes |
| `baia_norte_oeste`, `baia_norte_leste` | Baía Norte | Karenia e outros dinoflagelados |
| `baia_sul_oeste`, `baia_sul_leste` | Baía Sul | Karenia e outros dinoflagelados |
| `mar_norte` … `mar_extremo_sul` (5 setores) | Mar aberto, 5–30 km da costa, Itapoá → Passo de Torres | Noctiluca, dinoflagelados, Karenia em grande escala |

Lagoas e baías usam **Sentinel-2** (20 m, a cada ~2–5 dias) e o índice NDCI.
O mar usa **Sentinel-3 OLCI** (300 m, diário) com três sinais: **MCI** (pico de 709 nm —
dinoflagelado / alta biomassa), **NDNI** (490 × 709 nm — Noctiluca) e vermelho abaixo do normal
junto com MCI alto (água escura, tipo Karenia). Nos setores do mar o alerta olha as manchas mais
fortes (percentis 90 e 99), porque uma mancha de poucos km² não mexe na média de 2.000 km².
A faixa do mar foi traçada a partir de uma linha de costa aproximada (`data/costa_aproximada.json`);
a terra e as nuvens são removidas pixel a pixel.

**Como decide o alerta.** Para cada imagem, compara o NDCI da zona (mediana e percentil 90)
com o *normal da época* daquela zona: mediana das imagens a ±30 dias do mesmo dia do ano,
em todos os anos, ignorando ±30 dias em torno da própria data. Precisa passar de um
z-score robusto **e** de uma diferença mínima de NDCI:

- **atenção**: z ≥ 2 e ΔNDCI ≥ 0,015 (lagoas) / 0,02 (baías)
- **alerta**: z ≥ 3 e ΔNDCI ≥ 0,025 (lagoas) / 0,035 (baías)

Sinais extras: `agua_escura` (vermelho < 70% do normal com clorofila alta — padrão tipo
Karenia) e `escuma` (índice de material flutuante alto). Tudo em `monitor/config.py`.

Teste com a floração de 23/09/2024 na Lagoa dos Esteves: `python -m tests.test_analise`.

## Instalação (uma vez)

1. **Copernicus** — em https://shapps.dataspace.copernicus.eu/dashboard/ → *User settings* →
   *OAuth clients* → *Create*. Guarde o *client id* e o *secret* (o secret só aparece uma vez).
2. **Supabase** — rode `supabase/schema.sql` e depois `supabase/zonas_seed.sql` no SQL Editor.
   (Quem já tinha rodado a versão sem o mar: rode só `supabase/migracao_mar.sql`.)
   Pegue a URL do projeto, a chave `anon` e a `service_role` (Settings → API).
3. **E-mail** — conta Gmail com verificação em 2 etapas → *Senhas de app* → gere uma senha.
4. **GitHub** — crie um repositório com estes arquivos e cadastre em
   *Settings → Secrets and variables → Actions*:
   - Secrets: `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
     `SMTP_USER` (o Gmail), `SMTP_PASS` (senha de app), `EMAIL_TO` (destinatários, separados por vírgula)
   - Variable: `PAINEL_URL` (endereço do painel, para o link no e-mail)
5. **Histórico** — em *Actions → Carga do histórico → Run workflow* (início 2022-01-01).
   Isso monta a linha de base; leva de 20 a 60 minutos. Começar em 2022 poupa a cota mensal
   gratuita do Copernicus; se a cota acabar no meio, rode de novo no mês seguinte a partir de
   onde parou (o que já foi gravado não se perde).
6. **Painel** — preencha `docs/config.js` (URL + chave anon) e publique a pasta `docs/`:
   GitHub Pages (*Settings → Pages → branch main, pasta /docs*) ou suba os dois arquivos na Hostinger.

Depois disso o workflow **Monitor diário** roda sozinho às 18:17 (Brasília), coleta os
últimos 10 dias, avalia e manda e-mail só quando aparece atenção/alerta novo.

## Rodar no próprio computador

```bash
pip install -r requirements.txt
export CDSE_CLIENT_ID=... CDSE_CLIENT_SECRET=... SUPABASE_URL=... SUPABASE_SERVICE_KEY=...
python -m monitor.run historico 2022-01-01
python -m monitor.run diario
```

## Limitações

- Indicação **óptica**: não identifica espécie; confirmar com amostra.
- Nuvem bloqueia a observação; dias nublados simplesmente não entram.
- Zonas recuadas 40–150 m das margens; manchas coladas na praia podem escapar.
- Os contornos vêm do OpenStreetMap simplificado (`data/contornos_osm.json`); para ajustar,
  edite e rode `python monitor/build_zones.py` e `python -m monitor.run zonas`.

## Próximos passos possíveis

- Sentinel-3 também nas baías para reduzir buracos por nuvem.
- Traçar a faixa do mar com a linha de costa oficial (IBGE) em vez da aproximada.
- Landsat 8/9 como reforço do Sentinel-2.
