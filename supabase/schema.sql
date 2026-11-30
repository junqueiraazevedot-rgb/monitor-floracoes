-- Monitor de florações por satélite: tabelas no Supabase

create table if not exists public.zonas (
  id    text primary key,
  area  text not null,
  nome  text not null,
  tipo  text not null check (tipo in ('lagoa','baia','mar')),
  sensor text default 'S2',
  km2   real,
  geom  jsonb not null            -- GeoJSON (WGS84)
);

create table if not exists public.observacoes (
  zona        text not null references public.zonas(id),
  data        date not null,
  sensor      text not null default 'S2',
  n_pixels    integer,
  valid_frac  real,               -- fração da zona com água sem nuvem
  ndci_mean   real,
  ndci_p10    real,
  ndci_p50    real,
  ndci_p90    real,
  b04_p50     real,               -- reflectância no vermelho (água escura = Karenia)
  fai_p90     real,               -- material flutuante / escuma
  mci_p50     real,               -- Sentinel-3 (mar): pico de 709 nm
  mci_p90     real,
  mci_p99     real,
  ndni_p90    real,               -- Sentinel-3 (mar): Noctiluca
  ndni_p99    real,
  r665_p50    real,
  criado_em   timestamptz default now(),
  primary key (zona, data, sensor)
);

create table if not exists public.avaliacoes (
  zona        text not null references public.zonas(id),
  data        date not null,
  metrica     text,
  valor       real,
  base        real,
  spread      real,
  n_base      integer,
  z           real,
  delta       real,
  nivel       text not null check (nivel in ('normal','atencao','alerta')),
  sinais      text[] default '{}',
  valid_frac  real,
  notificado  boolean default false,
  atualizado_em timestamptz default now(),
  primary key (zona, data)
);

create index if not exists avaliacoes_nivel_idx on public.avaliacoes (nivel, data desc);

-- Leitura pública (painel usa a chave anon); gravação só com a service key (GitHub Actions)
alter table public.zonas       enable row level security;
alter table public.observacoes enable row level security;
alter table public.avaliacoes  enable row level security;

drop policy if exists "leitura publica" on public.zonas;
drop policy if exists "leitura publica" on public.observacoes;
drop policy if exists "leitura publica" on public.avaliacoes;
create policy "leitura publica" on public.zonas       for select using (true);
create policy "leitura publica" on public.observacoes for select using (true);
create policy "leitura publica" on public.avaliacoes  for select using (true);
