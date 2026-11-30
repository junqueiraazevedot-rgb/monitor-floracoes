-- Novos indicadores do mar (Sentinel-3): Mesodinium, Trichodesmium e cocolitoforídeo
alter table public.observacoes add column if not exists meso_p99  real;
alter table public.observacoes add column if not exists trico_km2 real;
alter table public.observacoes add column if not exists coco_km2  real;
