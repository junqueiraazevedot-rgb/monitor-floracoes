# Monitor de florações por satélite — SC

Acompanha, com imagens Sentinel-2 (Copernicus), o índice de clorofila (NDCI) em:

| Zona | Área | Alvo principal |
|---|---|---|
| `esteves` | Lagoa dos Esteves | cianobactéria |
| `conceicao_cima`, `conceicao_canal`, `conceicao_dentro` | Lagoa da Conceição | florações / escuma junto às pontes |
| `baia_norte_oeste`, `baia_norte_leste` | Baía Norte | Karenia e outros dinoflagelados |
| `baia_sul_oeste`, `baia_sul_leste` | Baía Sul | Karenia e outros dinoflagelados |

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
   Pegue a URL do projeto, a chave `anon` e a `service_role` (Settings → API).
3. **E-mail** — conta Gmail com verificação em 2 etapas → *Senhas de app* → gere uma senha.
4. **GitHub** — crie um repositório com estes arquivos e cadastre em
   *Settings → Secrets and variables → Actions*:
   - Secrets: `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
     `SMTP_USER` (o Gmail), `SMTP_PASS` (senha de app), `EMAIL_TO` (destinatários, separados por vírgula)
   - Variable: `PAINEL_URL` (endereço do painel, para o link no e-mail)
5. **Histórico** — em *Actions → Carga do histórico → Run workflow* (início 2019-01-01).
   Isso monta a linha de base; leva de 10 a 30 minutos.
6. **Painel** — preencha `docs/config.js` (URL + chave anon) e publique a pasta `docs/`:
   GitHub Pages (*Settings → Pages → branch main, pasta /docs*) ou suba os dois arquivos na Hostinger.

Depois disso o workflow **Monitor diário** roda sozinho às 18:17 (Brasília), coleta os
últimos 10 dias, avalia e manda e-mail só quando aparece atenção/alerta novo.

## Rodar no próprio computador

```bash
pip install -r requirements.txt
export CDSE_CLIENT_ID=... CDSE_CLIENT_SECRET=... SUPABASE_URL=... SUPABASE_SERVICE_KEY=...
python -m monitor.run historico 2019-01-01
python -m monitor.run diario
```

## Limitações

- Indicação **óptica**: não identifica espécie; confirmar com amostra.
- Nuvem bloqueia a observação; dias nublados simplesmente não entram.
- Zonas recuadas 40–150 m das margens; manchas coladas na praia podem escapar.
- Os contornos vêm do OpenStreetMap simplificado (`data/contornos_osm.json`); para ajustar,
  edite e rode `python monitor/build_zones.py` e `python -m monitor.run zonas`.

## Próximos passos possíveis

- Sentinel-3 (diário, 300 m) nas baías para reduzir buracos por nuvem.
- Landsat 8/9 como reforço do Sentinel-2.
- Módulo de Noctiluca (NDNI) no mar aberto.
