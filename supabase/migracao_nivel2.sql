-- Mar: indicadores do OLCI nível 2 e do SLSTR
alter table public.observacoes add column if not exists noct_km2   real;
alter table public.observacoes add column if not exists adg443_p50 real;
alter table public.observacoes add column if not exists chlnn_p50  real;
alter table public.observacoes add column if not exists sst_p90    real;
